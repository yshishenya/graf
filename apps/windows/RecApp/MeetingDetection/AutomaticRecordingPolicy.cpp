#include "AutomaticRecordingPolicy.h"

#include "../Support/AppStrings.h"

#include <algorithm>
#include <sstream>
#include <utility>

#ifdef _WIN32
#include <windows.h>
#endif

namespace graf::windows {
namespace {
using namespace std::chrono_literals;
constexpr std::size_t maximumPreferenceBytes = 64 * 1024;
constexpr std::string_view preferencesHeader = "graf.automatic-recording.v2\n";

bool validPreference(AutomaticRecordingPreference value) {
    return value == AutomaticRecordingPreference::always || value == AutomaticRecordingPreference::ask ||
        value == AutomaticRecordingPreference::never;
}

bool fresh(const TargetDetectionSnapshot& snapshot, DetectionClock::time_point now) {
    return snapshot.status == TargetDetectionStatus::ready && snapshot.observedAt <= now &&
        now - snapshot.observedAt <= 2s;
}

bool sameProcess(const TargetObservation& first, const TargetObservation& second) {
    return first.processId == second.processId && first.processCreatedAt == second.processCreatedAt &&
        VerifiedTargetRegistry::identityKey(first.identity) == VerifiedTargetRegistry::identityKey(second.identity) &&
        first.identity.targetKey == second.identity.targetKey;
}

std::string trackingKey(const VerifiedTargetIdentity& identity) {
    return VerifiedTargetRegistry::identityKey(identity) + ":" + identity.targetKey;
}
} // namespace

std::string_view automaticRecordingPreferenceLabel(AutomaticRecordingPreference value) noexcept {
    switch (value) {
        case AutomaticRecordingPreference::always: return AppStrings::TextUtf8(StringId::AutoPrefAlways);
        case AutomaticRecordingPreference::ask: return AppStrings::TextUtf8(StringId::AutoPrefAsk);
        case AutomaticRecordingPreference::never: return AppStrings::TextUtf8(StringId::AutoPrefNever);
    }
    return AppStrings::TextUtf8(StringId::AutoPrefAsk);
}

std::string_view automaticRecordingPreferenceToken(AutomaticRecordingPreference value) noexcept {
    switch (value) {
        case AutomaticRecordingPreference::always: return "always";
        case AutomaticRecordingPreference::ask: return "ask";
        case AutomaticRecordingPreference::never: return "never";
    }
    return "ask";
}

std::optional<AutomaticRecordingPreference> automaticRecordingPreferenceFromToken(
    std::string_view token) noexcept {
    if (token == "always") return AutomaticRecordingPreference::always;
    if (token == "ask") return AutomaticRecordingPreference::ask;
    if (token == "never") return AutomaticRecordingPreference::never;
    return std::nullopt;
}

AutomaticRecordingPreferenceStore AutomaticRecordingPreferenceStore::native() {
#ifdef _WIN32
    // The pre-catalog build could not save real V1 per-app rules. Leave V1 and
    // old global flags untouched; neither grants permissions in this format.
    constexpr auto key = L"Software\\GRAF\\Windows\\MeetingDetection";
    constexpr auto name = L"ApplicationRulesV2";
    return {
        [key, name]() -> std::optional<std::string> {
            DWORD bytes = 0;
            if (RegGetValueW(HKEY_CURRENT_USER, key, name, RRF_RT_REG_BINARY, nullptr, nullptr, &bytes) != ERROR_SUCCESS ||
                bytes > maximumPreferenceBytes) return std::nullopt;
            std::string value(bytes, '\0');
            if (RegGetValueW(HKEY_CURRENT_USER, key, name, RRF_RT_REG_BINARY, nullptr, value.data(), &bytes) != ERROR_SUCCESS)
                return std::nullopt;
            value.resize(bytes);
            return value;
        },
        [key, name](std::string_view value) {
            if (value.size() > maximumPreferenceBytes) return false;
            HKEY handle = nullptr;
            if (RegCreateKeyExW(HKEY_CURRENT_USER, key, 0, nullptr, 0, KEY_SET_VALUE, nullptr, &handle, nullptr) != ERROR_SUCCESS)
                return false;
            const auto result = RegSetValueExW(handle, name, 0, REG_BINARY,
                reinterpret_cast<const BYTE*>(value.data()), static_cast<DWORD>(value.size()));
            RegCloseKey(handle);
            return result == ERROR_SUCCESS;
        }
    };
#else
    return {[] { return std::optional<std::string>{}; }, [](std::string_view) { return false; }};
#endif
}

bool AutomaticRecordingPrerequisites::allowsStart() const {
    return visibleIndicatorAvailable && oneActionStopAvailable && !recordingAlreadyActive &&
        !suppressed && WindowsReadinessGate::evaluate(capture).recordingReady;
}

AutomaticRecordingPolicy::AutomaticRecordingPolicy(const VerifiedTargetRegistry& registry,
                                                   AutomaticRecordingPreferenceStore store)
    : registry_(registry), store_(std::move(store)) {
    const auto raw = store_.read ? store_.read() : std::nullopt;
    if (!raw || raw->size() > maximumPreferenceBytes || raw->compare(0, preferencesHeader.size(), preferencesHeader) != 0)
        return;
    std::istringstream input(raw->substr(preferencesHeader.size()));
    std::string line;
    std::map<std::string, AutomaticRecordingPreference> decoded;
    while (std::getline(input, line)) {
        const auto split = line.find('=');
        if (split == std::string::npos || !VerifiedTargetRegistry::validTargetKey(std::string_view(line).substr(0, split))) return;
        const auto value = line.substr(split + 1);
        if (value != "always" && value != "ask" && value != "never") return;
        if (!decoded.emplace(line.substr(0, split), value == "always" ? AutomaticRecordingPreference::always :
            value == "never" ? AutomaticRecordingPreference::never : AutomaticRecordingPreference::ask).second) return;
    }
    // A truncated last record must not accidentally authorize an Always rule.
    if (raw->back() != '\n') return;
    preferences_ = std::move(decoded);
}

AutomaticRecordingPreference AutomaticRecordingPolicy::preference(const VerifiedTargetIdentity& target) const {
    if (!registry_.contains(target) && !registry_.isConfigurableDynamicTarget(target))
        return AutomaticRecordingPreference::ask;
    const auto found = preferences_.find(target.targetKey);
    return found == preferences_.end() ? AutomaticRecordingPreference::ask : found->second;
}

bool AutomaticRecordingPolicy::save(std::map<std::string, AutomaticRecordingPreference> updated) {
    std::string bytes(preferencesHeader);
    for (const auto& [key, value] : updated) {
        if (!VerifiedTargetRegistry::validTargetKey(key) || !validPreference(value)) return false;
        bytes += key + "=" + (value == AutomaticRecordingPreference::always ? "always" :
            value == AutomaticRecordingPreference::never ? "never" : "ask") + "\n";
    }
    preferenceWriteFailed_ = bytes.size() > maximumPreferenceBytes || !store_.write || !store_.write(bytes);
    if (preferenceWriteFailed_) return false;
    preferences_ = std::move(updated);
    return true;
}

bool AutomaticRecordingPolicy::setPreference(const VerifiedTargetIdentity& target, AutomaticRecordingPreference value) {
    if (!validPreference(value) ||
        (!registry_.contains(target) && !registry_.isConfigurableDynamicTarget(target))) return false;
    const bool invalidatesStart = state_ == AutomaticPromptState::started && !recordingTarget_ &&
        target.targetKey == target_.identity.targetKey && preference(target) != value;
    auto updated = preferences_;
    updated[target.targetKey] = value;
    if (!save(std::move(updated))) return false;
    if (invalidatesStart) cancel();
    return true;
}

bool AutomaticRecordingPolicy::setAllPreferences(AutomaticRecordingPreference value) {
    const auto configurable = registry_.configurableTargets();
    if (!validPreference(value) || configurable.empty()) return false;
    const bool invalidatesStart = state_ == AutomaticPromptState::started && !recordingTarget_ &&
        preference(target_.identity) != value;
    auto updated = preferences_;
    for (const auto& target : configurable) updated[target.targetKey] = value;
    if (!save(std::move(updated))) return false;
    if (invalidatesStart) cancel();
    return true;
}

AutomaticRecordingSettingsSnapshot AutomaticRecordingPolicy::settings() const {
    AutomaticRecordingSettingsSnapshot result;
    result.preferenceWriteFailed = preferenceWriteFailed_;
    // ponytail: linear deduplication for at most 64 identities; index only if the catalog limit grows.
    for (const auto& target : registry_.configurableTargets()) {
        if (std::none_of(result.applications.begin(), result.applications.end(), [&](const auto& item) {
            return item.target.targetKey == target.targetKey;
        })) result.applications.push_back({target, preference(target)});
    }
    if (!result.applications.empty()) {
        const auto first = result.applications.front().preference;
        if (std::all_of(result.applications.begin(), result.applications.end(), [first](const auto& item) {
            return item.preference == first;
        })) result.bulkPreference = first;
    }
    return result;
}

bool AutomaticRecordingPolicy::currentTargetReady(const TargetDetectionSnapshot& snapshot,
                                                 DetectionClock::time_point now) const {
    return fresh(snapshot, now) && std::any_of(snapshot.observations.begin(), snapshot.observations.end(), [&](const auto& item) {
        return sameProcess(item, target_) && WindowsTargetDetector::isPromptCandidate(item, registry_);
    });
}

std::uint32_t AutomaticRecordingPolicy::secondsRemaining(DetectionClock::time_point now) const noexcept {
    if (state_ != AutomaticPromptState::countdown) return 0;
    if (!promptPresented_) return 8;
    if (now <= promptStartedAt_) return 8;
    const auto elapsed = std::chrono::duration_cast<std::chrono::seconds>(now - promptStartedAt_).count();
    return elapsed >= 8 ? 0 : static_cast<std::uint32_t>(8 - elapsed);
}

bool AutomaticRecordingPolicy::confirmPromptPresented(DetectionClock::time_point shownAt) noexcept {
    if (state_ != AutomaticPromptState::countdown || promptPresented_ || shownAt < promptStartedAt_) return false;
    promptStartedAt_ = shownAt;
    promptPresented_ = true;
    return true;
}

AutomaticRecordingDecision AutomaticRecordingPolicy::start(AutomaticStartReason reason, bool rememberChoice) {
    const auto saved = rememberChoice && setPreference(target_.identity, AutomaticRecordingPreference::always);
    auto& tracked = tracked_.at(trackingKey(target_.identity));
    tracked.handled = true;
    state_ = AutomaticPromptState::started;
    pendingSessionId_.clear();
    startEvidenceAt_ = tracked.lastSeen;
    return {state_, true, saved, reason, ++startGeneration_};
}

AutomaticRecordingDecision AutomaticRecordingPolicy::update(const TargetDetectionSnapshot& snapshot,
    const AutomaticRecordingPrerequisites& prerequisites, DetectionClock::time_point now) {
    if (state_ == AutomaticPromptState::started && !recordingTarget_) {
        // Do not replace the target/decision while native workers are starting.
        // Once invalidated, later fresh evidence cannot revive the same token.
        if (!startStillAllowed(snapshot, prerequisites, now)) {
            cancel();
            state_ = AutomaticPromptState::blocked;
        }
        return {state_};
    }
    if (!fresh(snapshot, now)) {
        state_ = AutomaticPromptState::blocked;
        return {state_};
    }
    for (const auto& item : snapshot.observations) {
        if (!WindowsTargetDetector::isPromptCandidate(item, registry_)) continue;
        const auto key = trackingKey(item.identity);
        auto [it, inserted] = tracked_.try_emplace(key, TrackedTarget{item, snapshot.observedAt, snapshot.observedAt, false});
        auto& tracked = it->second;
        if (!inserted && snapshot.observedAt < tracked.lastSeen) continue;
        if (snapshot.observedAt - tracked.lastSeen > 2s || !sameProcess(tracked.observation, item))
            tracked.firstSeen = snapshot.observedAt;
        tracked.observation = item;
        tracked.lastSeen = snapshot.observedAt;
        // A manual recording already covers this meeting; Stop must not restart it.
        if (prerequisites.recordingAlreadyActive) tracked.handled = true;
    }
    for (auto it = tracked_.begin(); it != tracked_.end();) {
        if (snapshot.observedAt - it->second.lastSeen >= 15s) it = tracked_.erase(it);
        else ++it;
    }
    if (state_ == AutomaticPromptState::countdown) {
        if (!currentTargetReady(snapshot, now) || !prerequisites.allowsStart()) {
            state_ = AutomaticPromptState::blocked;
            return {state_};
        }
        const auto value = preference(target_.identity);
        if (value == AutomaticRecordingPreference::never) state_ = AutomaticPromptState::suppressed;
        else if (value == AutomaticRecordingPreference::always) return start(AutomaticStartReason::savedPreference, false);
        else if (secondsRemaining(now) == 0 && !target_.isHeuristic) return start(AutomaticStartReason::promptExpired, false);
        return {state_};
    }
    state_ = AutomaticPromptState::idle;
    for (auto& [key, tracked] : tracked_) {
        (void)key;
        if (tracked.handled || tracked.lastSeen != snapshot.observedAt) continue;
        target_ = tracked.observation;
        if (preference(target_.identity) == AutomaticRecordingPreference::never) {
            state_ = AutomaticPromptState::suppressed;
            continue;
        }
        if (tracked.lastSeen - tracked.firstSeen < 5s) { state_ = AutomaticPromptState::detecting; continue; }
        if (!prerequisites.allowsStart()) { state_ = AutomaticPromptState::blocked; return {state_}; }
        if (preference(target_.identity) == AutomaticRecordingPreference::always)
            return start(AutomaticStartReason::savedPreference, false);
        promptStartedAt_ = now;
        promptPresented_ = false;
        state_ = AutomaticPromptState::countdown;
        return {state_};
    }
    return {state_};
}

AutomaticRecordingDecision AutomaticRecordingPolicy::recordNow(bool rememberChoice, const TargetDetectionSnapshot& snapshot,
    const AutomaticRecordingPrerequisites& prerequisites, DetectionClock::time_point now) {
    if (state_ != AutomaticPromptState::countdown || !promptPresented_) return {state_};
    if (now < promptStartedAt_ || !currentTargetReady(snapshot, now) || !prerequisites.allowsStart() ||
        preference(target_.identity) == AutomaticRecordingPreference::never) {
        state_ = AutomaticPromptState::blocked;
        return {state_};
    }
    // A delayed UI callback after expiry is a timer outcome, never remembrance.
    return secondsRemaining(now) == 0 ? start(AutomaticStartReason::promptExpired, false) :
        start(AutomaticStartReason::promptButton, rememberChoice);
}

AutomaticRecordingDecision AutomaticRecordingPolicy::refuse(bool rememberChoice, DetectionClock::time_point now) {
    if (state_ != AutomaticPromptState::countdown || !promptPresented_ || now < promptStartedAt_ || secondsRemaining(now) == 0) return {state_};
    const auto saved = rememberChoice && setPreference(target_.identity, AutomaticRecordingPreference::never);
    cancel();
    state_ = AutomaticPromptState::refused;
    return {state_, false, saved};
}

void AutomaticRecordingPolicy::captureAccepted() {
    if (state_ != AutomaticPromptState::started || recordingTarget_) return;
    recordingTarget_ = target_.identity;
    lastCaptureEvidenceAt_ = tracked_.at(trackingKey(*recordingTarget_)).lastSeen;
    lastCaptureSnapshotAt_ = lastCaptureEvidenceAt_;
    captureAbsentSince_.reset();
    pendingSessionId_.clear();
}

bool AutomaticRecordingPolicy::canBindStart(std::uint64_t generation) const noexcept {
    return generation != 0 && generation == startGeneration_ && state_ == AutomaticPromptState::started &&
        !recordingTarget_ && pendingSessionId_.empty();
}

bool AutomaticRecordingPolicy::bindStart(std::uint64_t generation, std::string_view sessionId) {
    if (!canBindStart(generation) || sessionId.empty()) return false;
    pendingSessionId_ = sessionId;
    return true;
}

bool AutomaticRecordingPolicy::hasPendingStart(std::string_view sessionId) const noexcept {
    return !sessionId.empty() && pendingSessionId_ == sessionId && !recordingTarget_ &&
        state_ == AutomaticPromptState::started;
}

bool AutomaticRecordingPolicy::startStillAllowed(const TargetDetectionSnapshot& snapshot,
    const AutomaticRecordingPrerequisites& prerequisites, DetectionClock::time_point now) const {
    return prerequisites.allowsStart() && preference(target_.identity) != AutomaticRecordingPreference::never &&
        snapshot.observedAt >= startEvidenceAt_ && currentTargetReady(snapshot, now);
}

bool AutomaticRecordingPolicy::acceptStart(std::uint64_t generation, std::string_view sessionId,
    const TargetDetectionSnapshot& snapshot, const AutomaticRecordingPrerequisites& prerequisites,
    DetectionClock::time_point now) {
    if (generation == 0 || generation != startGeneration_ || !hasPendingStart(sessionId)) return false;
    if (!startStillAllowed(snapshot, prerequisites, now)) {
        cancel();
        return false;
    }
    captureAccepted();
    lastCaptureEvidenceAt_ = lastCaptureSnapshotAt_ = snapshot.observedAt;
    return true;
}

bool AutomaticRecordingPolicy::shouldStopCapture(const TargetDetectionSnapshot& snapshot, bool captureActive,
                                                 DetectionClock::time_point now) {
    if (!recordingTarget_) return false;
    if (!captureActive) {
        recordingTarget_.reset();
        captureAbsentSince_.reset();
        return false;
    }
    if (!fresh(snapshot, now) || snapshot.observedAt < lastCaptureSnapshotAt_) {
        captureAbsentSince_.reset();
    } else if (snapshot.observedAt > lastCaptureSnapshotAt_) {
        if (snapshot.observedAt - lastCaptureSnapshotAt_ > 2s) captureAbsentSince_.reset();
        lastCaptureSnapshotAt_ = snapshot.observedAt;
        const auto key = trackingKey(*recordingTarget_);
        const bool present = std::any_of(snapshot.observations.begin(), snapshot.observations.end(), [&](const auto& item) {
            return trackingKey(item.identity) == key &&
                WindowsTargetDetector::isPromptCandidate(item, registry_);
        });
        if (present) {
            lastCaptureEvidenceAt_ = snapshot.observedAt;
            captureAbsentSince_.reset();
        } else if (!captureAbsentSince_) {
            captureAbsentSince_ = snapshot.observedAt;
        }
    }
    if ((captureAbsentSince_ && lastCaptureSnapshotAt_ - *captureAbsentSince_ >= 15s) ||
        now - lastCaptureEvidenceAt_ >= 600s) {
        cancel();
        return true;
    }
    return false;
}

void AutomaticRecordingPolicy::cancel() noexcept {
    ++startGeneration_;
    pendingSessionId_.clear();
    recordingTarget_.reset();
    captureAbsentSince_.reset();
    // Avoid allocating a key from a noexcept Stop/dismissal path.
    for (auto& [key, tracked] : tracked_) {
        (void)key;
        if (tracked.observation.identity.executableFingerprint == target_.identity.executableFingerprint &&
            tracked.observation.identity.publisherFingerprint == target_.identity.publisherFingerprint &&
            tracked.observation.identity.registryVersion == target_.identity.registryVersion) tracked.handled = true;
    }
    state_ = AutomaticPromptState::idle;
}

} // namespace graf::windows
