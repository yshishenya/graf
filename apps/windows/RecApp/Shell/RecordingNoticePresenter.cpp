#include "RecordingNoticePresenter.h"
#include "ShellPalette.h"
#include "../Support/AppStrings.h"
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <new>
#include <utility>

#ifdef _WIN32
#include <windows.h>
#endif

namespace graf::windows {
RecordingNoticePresenter::~RecordingNoticePresenter() {
#ifdef _WIN32
    destroyExitingWindow();
#endif
    finish(false);
}

namespace {
std::size_t identity(const NoticeContent& content) { return std::hash<std::string>{}(content.id); }
bool significant(NoticeKind kind) {
    return kind == NoticeKind::summaryReady || kind == NoticeKind::shortRecording || kind == NoticeKind::problem;
}
#ifdef _WIN32
constexpr wchar_t kClass[] = L"GrafNotificationCard";
constexpr wchar_t kButtonProc[] = L"GrafNotificationButtonProc";
constexpr wchar_t kExitingClass[] = L"GrafNotificationCardExiting";
constexpr wchar_t kExitingTag[] = L"GrafNotificationExitOwner";
constexpr wchar_t kCloseRevealProp[] = L"GrafNotificationCloseRevealed";
constexpr wchar_t kDark[] = L"GrafNotificationDark";
constexpr wchar_t kBrush[] = L"GrafNotificationBrush";
constexpr UINT_PTR kTick = 1;
constexpr UINT_PTR kAnimTimer = 2;
constexpr double kEnterDurationMs = 400.0;
constexpr double kExitDurationMs = 320.0;

bool highContrast() {
    HIGHCONTRASTW value{}; value.cbSize = sizeof(value);
    return SystemParametersInfoW(SPI_GETHIGHCONTRAST, sizeof(value), &value, 0) &&
        (value.dwFlags & HCF_HIGHCONTRASTON);
}

// Cubic bezier ease-in-out (0.42, 0, 0.58, 1) matching clean-room slide curve.
double easeInOut(double t) {
    t = std::clamp(t, 0.0, 1.0);
    const double u0 = 0.42, u1 = 0.58;
    double s = t;
    for (int i = 0; i < 6; ++i) {
        const double inv = 1.0 - s;
        const double x = 3.0 * inv * inv * s * u0 + 3.0 * inv * s * s * u1 + s * s * s;
        const double dx = 3.0 * inv * inv * u0 + 6.0 * inv * s * (u1 - u0) + 3.0 * s * s * (1.0 - u1);
        if (std::abs(dx) < 1e-6) break;
        s = std::clamp(s - (x - t) / dx, 0.0, 1.0);
    }
    const double inv = 1.0 - s;
    return 3.0 * inv * s * s + s * s * s;
}

void installClippedCardRegion(HWND window, int width, int height, int inset, int dpi, int clipWidth, bool includeClose = false) {
    const int d = dpi ? dpi : 96;
    const int radius = MulDiv(32, d, 96);
    auto region = CreateRoundRectRgn(inset, inset, inset + width + 1, inset + height + 1, radius, radius);
    if (!region) return;
    bool ok = true;
    if (includeClose) {
        const int closeSize = MulDiv(28, d, 96);
        auto closeRegion = CreateEllipticRgn(0, 0, closeSize + 1, closeSize + 1);
        if (!closeRegion) {
            DeleteObject(region);
            return;
        }
        ok = CombineRgn(region, region, closeRegion, RGN_OR) != ERROR;
        DeleteObject(closeRegion);
    }
    if (ok) {
        if (clipWidth > 0 && clipWidth < width + 2 * inset) {
            auto clip = CreateRectRgn(0, 0, clipWidth, height + 2 * inset + 2);
            if (clip) {
                CombineRgn(region, region, clip, RGN_AND);
                DeleteObject(clip);
            }
        }
        if (!SetWindowRgn(window, region, TRUE)) DeleteObject(region);
        else region = nullptr;
    }
    if (region) DeleteObject(region);
}

bool cursorOverCard(HWND window) {
    RECT rect{};
    POINT point{};
    if (!GetWindowRect(window, &rect) || !GetCursorPos(&point) || !PtInRect(&rect, point)) return false;
    // Use the installed shape, including the separate close hit region.
    const auto region = CreateRectRgn(0, 0, 0, 0);
    if (!region) return false;
    const bool inside = GetWindowRgn(window, region) != ERROR &&
        PtInRegion(region, point.x - rect.left, point.y - rect.top);
    DeleteObject(region);
    return inside;
}
#endif
}

void RecordingNoticePresenter::recordHistory(const NoticeContent& content, Clock::time_point until) {
    const auto key = identity(content);
    if (std::any_of(seen_.begin(), seen_.end(), [&](const auto& entry) { return entry.identity == key && entry.kind == content.kind; })) return;
    // Bounded deduplication; if flooded, refuse new presentation and history insertion until expiry.
    if (seen_.size() >= 256) return;
    bool recorded = false, consumed = false;
    for (std::size_t i = 0; i < history_.size(); ++i)
        if (history_[i].kind == content.kind && historyIdentities_[i] && historyIdentities_[i]->identity == key) {
            recorded = true;
            consumed = historyIdentities_[i]->consumed;
        }
    if (significant(content.kind) && !recorded) {
        history_.insert(history_.begin(), {++historySequence_, std::chrono::system_clock::now(), content.kind});
        historyIdentities_.insert(historyIdentities_.begin(), HistoryIdentity{key, false});
        if (history_.size() > 50) { history_.pop_back(); historyIdentities_.pop_back(); }
    }
    seen_.push_back({key, content.kind, until, consumed});
}

void RecordingNoticePresenter::recordProblemHistory(const std::string& id, Clock::time_point until, Clock::time_point now) {
    if (id.empty() || id.size() > 1024 || until <= now) return;
    until = std::min(until, now + std::chrono::seconds(300));
    recordHistory({NoticeKind::problem, id, L"", L"", {}}, until);
    const auto key = std::hash<std::string>{}(id);
    for (auto& entry : seen_)
        if (entry.kind == NoticeKind::problem && entry.identity == key && !entry.shown)
            entry.until = std::max(entry.until, until);
}

void RecordingNoticePresenter::recordSummaryReadyHistory(const std::string& id, Clock::time_point until, Clock::time_point now) {
    if (id.empty() || id.size() > 1024 || until <= now) return;
    until = std::min(until, now + std::chrono::seconds(300));
    recordHistory({NoticeKind::summaryReady, id, L"", L"", {}}, until);
    const auto key = std::hash<std::string>{}(id);
    for (auto& entry : seen_)
        if (entry.kind == NoticeKind::summaryReady && entry.identity == key && !entry.shown)
            entry.until = std::max(entry.until, until);
}

void RecordingNoticePresenter::allowSummaryRequeue(const std::string& id, NoticeKind kind) {
    const auto key = std::hash<std::string>{}(id);
    for (auto& entry : seen_)
        if (entry.kind == kind && entry.identity == key)
            entry.shown = false;
}

void RecordingNoticePresenter::updateVisibleText(const std::string& id, std::wstring title, std::wstring body) {
    if (!visible_ || content_.id != id) return;
    if (content_.title == title && content_.body == body) return;
    content_.title = std::move(title);
    content_.body = std::move(body);
#ifdef _WIN32
    try { if (!updateWindow()) invalidate(); }
    catch (...) { invalidate(); }
#endif
}

void RecordingNoticePresenter::markConsumed(const NoticeContent& content) {
    const auto key = identity(content);
    for (auto& entry : seen_)
        if (entry.identity == key && entry.kind == content.kind) entry.shown = true;
    for (std::size_t i = 0; i < history_.size(); ++i)
        if (history_[i].kind == content.kind && historyIdentities_[i] && historyIdentities_[i]->identity == key)
            historyIdentities_[i]->consumed = true;
}

InteractionPermit RecordingNoticePresenter::readInteractionPermit() const noexcept {
    try {
        if (interactionPermitProvider) return interactionPermitProvider();
    } catch (...) { return {}; }
#ifdef _WIN32
    return {};
#else
    return {true, 1}; // deterministic portable seam, never native visibility evidence
#endif
}

bool RecordingNoticePresenter::requireInteraction() {
    const auto token = generation_;
    const auto permit = readInteractionPermit();
    if (token != generation_) return false;
    if (permit.allowed && permit.epoch != 0 && permit.epoch == interactionEpoch_) return true;
    invalidatePresentation();
    return false;
}

std::wstring_view RecordingNoticePresenter::historyMessage(NoticeKind kind) noexcept {
    if (kind == NoticeKind::summaryReady) return AppStrings::Text(StringId::NoticeSummaryReadyHistory);
    if (kind == NoticeKind::shortRecording) return message();
    if (kind == NoticeKind::problem) return AppStrings::Text(StringId::NoticeProblemHistory);
    return {};
}

bool RecordingNoticePresenter::suppressedByPreference(NoticeKind kind) const noexcept {
    if (quiet_ && kind != NoticeKind::recordingPrompt && kind != NoticeKind::preview) return true;
    if (kind == NoticeKind::shortRecording && !showShortRecordings_) return true;
    if (kind == NoticeKind::summaryReady && !showSummaryReady_) return true;
    return false;
}

bool RecordingNoticePresenter::present(NoticeContent content, Clock::time_point now, Clock::time_point deadline,
    std::function<void(NoticeAction)> onAction, std::function<void()> onClose, NoticePresentationHooks hooks) {
    if (preparing_) return false; // a claim cannot overwrite an owned, still-hidden HWND
    if (deadline <= now || content.id.empty() || content.buttons.size() > 3 || content.id.size() > 1024 ||
        content.title.size() > 4096 || content.body.size() > 4096 || content.checkboxTitle.size() > 1024 ||
        static_cast<int>(content.kind) < 0 || static_cast<int>(content.kind) > 5) return false;
    for (std::size_t i = 0; i < content.buttons.size(); ++i) {
        const auto& button = content.buttons[i];
        if (button.title.empty() || button.title.size() > 1024 || static_cast<int>(button.action) < 0 || static_cast<int>(button.action) > 5) return false;
        for (std::size_t j = 0; j < i; ++j) if (content.buttons[j].action == button.action) return false;
    }
    tick(now);
    if (content.kind == NoticeKind::preview && occupied()) return false;
    if (content.kind == NoticeKind::shortRecording) {
        content.title = std::wstring(AppStrings::Text(StringId::NoticeShortTitle));
        content.body = shortBody();
        content.buttons = {{std::wstring(AppStrings::Text(StringId::NoticeShortDontShow)), NoticeAction::hideShortRecordings}};
        content.checkboxTitle.clear();
    }
    std::stable_sort(content.buttons.begin(), content.buttons.end(), [](const auto& a, const auto& b) {
        const auto primary = [](NoticeAction action) { return action == NoticeAction::record || action == NoticeAction::joinAndRecord || action == NoticeAction::openRecording; };
        return primary(a.action) < primary(b.action);
    });
    const bool same = visible_ && content.kind == content_.kind && content.id == content_.id;
    if (same) {
        // Controls and callbacks update; the original deadline/generation/focus do not.
        content_ = std::move(content);
        actionPending_ = false;
        if (content_.kind == NoticeKind::meeting) deadline_ = std::min(deadline_, deadline);
        onAction_ = std::move(onAction); onClose_ = std::move(onClose);
        hooks_.onExpired = std::move(hooks.onExpired); hooks_.onInvalidated = std::move(hooks.onInvalidated);
        hooks_.onRememberChanged = std::move(hooks.onRememberChanged);
#ifdef _WIN32
        try { if (!updateWindow()) { invalidate(); return false; } }
        catch (...) { invalidate(); return false; }
#endif
        return visible_ && requireInteraction();
    }
    if (content.kind == NoticeKind::recordingPrompt) content.rememberChoice = false;
    else content.checkboxTitle.clear();
    if (content.kind == NoticeKind::preview) deadline = std::min(deadline, now + std::chrono::seconds(6));
    if (significant(content.kind)) deadline = std::min(deadline, now + std::chrono::seconds(20));
    if (content.kind != NoticeKind::preview) recordHistory(content, deadline);
    const auto key = identity(content);
    const auto seen = std::find_if(seen_.begin(), seen_.end(), [&](const auto& e) { return e.identity == key && e.kind == content.kind; });
    if (suppressedByPreference(content.kind)) {
        markConsumed(content);
        return false;
    }
    if (content.kind != NoticeKind::preview && (seen == seen_.end() || seen->shown)) return false;
    const auto permit = readInteractionPermit();
    if (!permit.allowed || permit.epoch == 0) return false;
    if (visible_ && static_cast<int>(content.kind) <= static_cast<int>(content_.kind)) {
        if (content.kind == NoticeKind::shortRecording && (!pendingShort_ || pendingShort_->content.id != content.id))
            pendingShort_ = PendingShort{std::move(content), std::min(deadline, now + std::chrono::seconds(20)),
                std::move(onAction), std::move(onClose), std::move(hooks), permit.epoch};
        return false;
    }
    const auto beforeDismiss = generation_;
    if (visible_) invalidate();
    // An invalidation callback may have installed or cancelled another event.
    if (visible_ || generation_ > beforeDismiss + 1) return false;
    content_ = std::move(content);
    deadline_ = deadline; lastTick_ = now; holdStarted_.reset(); actionPending_ = false;
    ++generation_;
    const auto token = generation_;
    onAction_ = std::move(onAction); onClose_ = std::move(onClose);
    hooks_ = std::move(hooks);
    interactionEpoch_ = permit.epoch;
    const auto preparedAt = Clock::now();
    preparing_ = true;
    struct Preparing { bool& value; ~Preparing() { value = false; } } preparing{preparing_};
    try {
#ifdef _WIN32
        if (!createWindow()) { dismiss(); return false; }
#endif
        if (!requireInteraction()) return false;
        auto claim = hooks_.beforeFirstShow;
        if (claim && !claim()) { if (token == generation_) dismiss(); return false; }
        if (token != generation_) return false;
        if (!requireInteraction()) return false;
        // Do not show a meeting whose claim consumed its remaining hard deadline.
        const auto elapsed = Clock::now() - preparedAt;
        if (content_.kind == NoticeKind::meeting && now + elapsed >= deadline_) { dismiss(); return false; }
#ifdef _WIN32
        visible_ = showWindow();
#else
        visible_ = true; // portable model only, not evidence of a native window
#endif
        if (!visible_) { if (token == generation_) dismiss(); return false; }
        if (!requireInteraction()) return false;
        if (content_.kind == NoticeKind::meeting && now + (Clock::now() - preparedAt) >= deadline_) {
            dismiss(); return false;
        }
        if (content_.kind == NoticeKind::recordingPrompt) {
            const auto shownAfter = Clock::now() - preparedAt;
            deadline_ = now + shownAfter + std::chrono::seconds(8);
            lastTick_ = now + shownAfter;
        }
        markConsumed(content_);
        preparing_ = false;
        auto presented = hooks_.onPresented;
        if (presented) presented();
        return token == generation_ && visible_;
    } catch (...) {
        if (token == generation_) dismiss();
        return false;
    }
}
void RecordingNoticePresenter::queueShortRecordingDiscarded(Clock::time_point now, std::function<void()> onPresented) {
    tick(now);
    NoticeContent content{NoticeKind::shortRecording, "short-recording-" + std::to_string(++shortSequence_),
                          std::wstring(AppStrings::Text(StringId::NoticeShortTitle)), std::wstring(shortBody()),
                          {{std::wstring(AppStrings::Text(StringId::NoticeShortDontShow)), NoticeAction::hideShortRecordings}}};
    const auto until = now + std::chrono::milliseconds(durationMilliseconds);
    const auto key = identity(content);
    recordHistory(content, until);
    const bool tracked = std::any_of(seen_.begin(), seen_.end(), [&](const auto& entry) {
        return entry.identity == key && entry.kind == content.kind;
    });
    if (!tracked) return;
    pendingShort_.reset();
    if (quiet_ || !showShortRecordings_) { markConsumed(content); return; }
    const auto permit = readInteractionPermit();
    if (!permit.allowed || permit.epoch == 0) return;
    NoticePresentationHooks hooks;
    hooks.onPresented = std::move(onPresented);
    pendingShort_ = PendingShort{std::move(content), until, {}, {}, std::move(hooks), permit.epoch};
}
bool RecordingNoticePresenter::allowsHold() const noexcept {
    return content_.kind == NoticeKind::preview || significant(content_.kind);
}
void RecordingNoticePresenter::setInteraction(bool hovered, bool focused, Clock::time_point now) {
    if (!visible_) return;
#ifdef _WIN32
    const bool reveal = hovered || focused;
    if (reveal != closeRevealed_) {
        closeRevealed_ = reveal;
        if (window_) {
            auto hwnd = static_cast<HWND>(window_);
            if (reveal) SetPropW(hwnd, kCloseRevealProp, reinterpret_cast<HANDLE>(1));
            else RemovePropW(hwnd, kCloseRevealProp);
            const bool showClose = reveal || highContrast();
            if (auto closeBtn = GetDlgItem(hwnd, 100)) {
                ShowWindow(closeBtn, showClose ? SW_SHOWNA : SW_HIDE);
            }
            const auto dpi = static_cast<int>(GetDpiForWindow(hwnd));
            const int inset = MulDiv(14, dpi ? dpi : 96, 96);
            installClippedCardRegion(hwnd, cardOuterWidth_ - 2 * inset, cardOuterHeight_ - 2 * inset,
                inset, dpi ? dpi : 96, animatingIn_ ? animClipWidth_ : 0, showClose);
            RedrawWindow(hwnd, nullptr, nullptr, RDW_INVALIDATE | RDW_ALLCHILDREN);
        }
    }
#endif
    if (!allowsHold()) return;
    if (hovered || focused) {
        if (expired(now)) return;
        if (!holdStarted_) holdStarted_ = now;
    } else if (holdStarted_) {
        // Preserve Windows pause-and-resume contract (remaining display time is restored on leave).
        deadline_ += std::max(Clock::duration::zero(), now - *holdStarted_);
        holdStarted_.reset();
    }
}
void RecordingNoticePresenter::tick(Clock::time_point now) {
    if (visible_ && !requireInteraction()) return;
    seen_.erase(std::remove_if(seen_.begin(), seen_.end(), [&](const auto& e) {
        return e.until <= now && !(visible_ && e.kind == content_.kind && e.identity == identity(content_));
    }), seen_.end());
#ifdef _WIN32
    if (visible_) {
        auto window = static_cast<HWND>(window_);
        if (!window || !IsWindowVisible(window) || IsIconic(window)) { invalidatePresentation(); return; }
        if (animatingIn_) {
            const double elapsed = static_cast<double>(GetTickCount64() - enterStartedMs_);
            const double t = std::clamp(elapsed / kEnterDurationMs, 0.0, 1.0);
            const int offset = static_cast<int>(std::lround((1.0 - easeInOut(t)) * cardOuterWidth_));
            const auto dpi = static_cast<int>(GetDpiForWindow(window));
            const int inset = MulDiv(14, dpi ? dpi : 96, 96);
            animClipWidth_ = t >= 1.0 ? 0 : std::max(1, cardOuterWidth_ - offset);
            SetWindowPos(window, nullptr, targetX_ + offset, targetY_, cardOuterWidth_, cardOuterHeight_,
                SWP_NOACTIVATE | SWP_NOZORDER | SWP_NOSIZE);
            installClippedCardRegion(window, cardOuterWidth_ - 2 * inset,
                cardOuterHeight_ - 2 * inset, inset, dpi ? dpi : 96, animClipWidth_, closeRevealed_ || highContrast());
            if (t >= 1.0) { animatingIn_ = false; animClipWidth_ = 0; KillTimer(window, kAnimTimer); }
        }
        const auto focused = GetFocus();
        setInteraction(cursorOverCard(window), focused == window || IsChild(window, focused), now);
    }
#endif
    if (visible_ && content_.kind == NoticeKind::recordingPrompt &&
        (now < lastTick_ || now - lastTick_ > std::chrono::milliseconds(2500))) { invalidatePresentation(); return; }
    lastTick_ = now;
    if (expired(now)) {
        auto expiredCallback = hooks_.onExpired;
        finish(false, true);
        if (expiredCallback) expiredCallback();
    }
    if (pendingShort_ && now >= pendingShort_->until) pendingShort_.reset();
}
bool RecordingNoticePresenter::presentPendingShort(Clock::time_point now) {
    if (pendingShort_ && now >= pendingShort_->until) pendingShort_.reset();
    if (pendingShort_) {
        const auto permit = readInteractionPermit();
        if (!permit.allowed || permit.epoch != pendingShort_->interactionEpoch) {
            invalidatePresentation();
            return false;
        }
    }
    if (quiet_ || !showShortRecordings_ || (visible_ && content_.kind >= NoticeKind::shortRecording) || !pendingShort_) return false;
    auto pending = std::move(*pendingShort_); pendingShort_.reset();
    return present(std::move(pending.content), now, now + std::chrono::seconds(20),
        std::move(pending.onAction), std::move(pending.onClose), std::move(pending.hooks));
}
void RecordingNoticePresenter::finish(bool invalidated, bool allowExitAnimation) {
    auto callback = invalidated ? std::move(hooks_.onInvalidated) : std::function<void()>{};
    visible_ = false; ++generation_; holdStarted_.reset(); actionPending_ = false;
    interactionEpoch_ = 0;
    onClose_ = {}; onAction_ = {}; hooks_ = {};
#ifdef _WIN32
    destroyWindow(allowExitAnimation && !invalidated);
#else
    (void)allowExitAnimation;
#endif
    if (callback) callback();
}
void RecordingNoticePresenter::dismiss() { finish(false); }
void RecordingNoticePresenter::invalidate() { finish(true); }
void RecordingNoticePresenter::invalidatePresentation() {
    pendingShort_.reset();
    content_.rememberChoice = false;
#ifdef _WIN32
    explicitFocus_ = false; // lock/desktop/sleep is not an explicit close gesture
#endif
    invalidate();
}
void RecordingNoticePresenter::setQuiet(bool quiet) {
    quiet_ = quiet;
    if (quiet) {
        pendingShort_.reset();
        if (visible_ && content_.kind != NoticeKind::recordingPrompt && content_.kind != NoticeKind::preview) invalidate();
    }
}
void RecordingNoticePresenter::setShowShortRecordings(bool show) {
    showShortRecordings_ = show;
    if (!show) {
        pendingShort_.reset();
        if (visible_ && content_.kind == NoticeKind::shortRecording) invalidate();
    }
}
void RecordingNoticePresenter::setShowSummaryReady(bool show) {
    showSummaryReady_ = show;
    if (!show && visible_ && content_.kind == NoticeKind::summaryReady) invalidate();
}
void RecordingNoticePresenter::resetContext() {
    pendingShort_.reset();
    auto invalidated = hooks_.onInvalidated;
    dismiss(); content_ = {}; history_.clear(); historyIdentities_.clear(); seen_.clear();
    quiet_ = false; showShortRecordings_ = true; showSummaryReady_ = true;
    if (invalidated) invalidated();
}
void RecordingNoticePresenter::resolveProblem(const std::string& id) {
    const auto key = std::hash<std::string>{}(id);
    seen_.erase(std::remove_if(seen_.begin(), seen_.end(), [&](const auto& e) {
        return e.kind == NoticeKind::problem && e.identity == key;
    }), seen_.end());
    for (std::size_t i = 0; i < history_.size(); ++i)
        if (history_[i].kind == NoticeKind::problem && historyIdentities_[i] && historyIdentities_[i]->identity == key)
            historyIdentities_[i].reset();
    if (visible_ && content_.kind == NoticeKind::problem && content_.id == id) invalidate();
}
void RecordingNoticePresenter::close() { close(generation_); }
void RecordingNoticePresenter::close(std::uint64_t token) {
    if (!visible_ || token != generation_) return;
    if (!requireInteraction()) return;
    auto callback = onClose_;
    finish(false, true);
    if (callback) callback();
    if (!occupied() && pendingShort_ && onPendingShortUnblocked) onPendingShortUnblocked();
}
void RecordingNoticePresenter::invoke(NoticeAction action) { invoke(action, generation_, Clock::now()); }
void RecordingNoticePresenter::invoke(NoticeAction action, std::uint64_t token, Clock::time_point now) {
    if (!visible_ || token != generation_ || actionPending_) return;
    if (!requireInteraction() || expired(now)) return;
    if (content_.kind == NoticeKind::recordingPrompt &&
        (now < lastTick_ || now - lastTick_ > std::chrono::milliseconds(2500))) { invalidatePresentation(); return; }
    const bool offered = std::any_of(content_.buttons.begin(), content_.buttons.end(), [action](const auto& b) { return b.action == action; });
    if (!offered) return;
    auto callback = onAction_;
    auto hideShort = (content_.kind == NoticeKind::shortRecording && action == NoticeAction::hideShortRecordings)
        ? onHideShortRecordings : std::function<void()>{};
    if (content_.kind == NoticeKind::meeting && (action == NoticeAction::join || action == NoticeAction::joinAndRecord)) {
        // A click is not handoff. Keep close/expiry available, block every action
        // before native layout/callback can reenter, and preserve this deadline.
        actionPending_ = true;
        content_.body += AppStrings::Text(StringId::NoticeOpeningSuffix);
#ifdef _WIN32
        try { if (!updateWindow()) { invalidate(); return; } }
        catch (...) { invalidate(); return; }
#endif
        if (!visible_ || token != generation_ || !requireInteraction()) return;
    } else dismiss(); // Record/skip/problem/hide actions remain terminal before callback.
    if (callback) callback(action);
    if (hideShort) hideShort();
}
void RecordingNoticePresenter::setRememberChoice(bool value) {
    if (!visible_ || content_.kind != NoticeKind::recordingPrompt) return;
    if (!requireInteraction()) return;
    content_.rememberChoice = value;
#ifdef _WIN32
    if (window_) {
        auto checkbox = GetDlgItem(static_cast<HWND>(window_), 201);
        SendMessageW(checkbox, BM_SETCHECK, value ? BST_CHECKED : BST_UNCHECKED, 0);
        InvalidateRect(checkbox, nullptr, FALSE);
    }
#endif
    auto callback = hooks_.onRememberChanged;
    if (callback) callback(value);
}
void RecordingNoticePresenter::setDarkTheme(bool dark) {
    if (themeExplicit_ && dark_ == dark) return;
    themeExplicit_ = true;
    dark_ = dark;
    reposition();
}
void RecordingNoticePresenter::reposition() {
    if (visible_ && !requireInteraction()) return;
#ifdef _WIN32
    if (visible_) {
        try { if (!updateWindow()) invalidate(); }
        catch (...) { invalidate(); }
    }
#endif
}
void RecordingNoticePresenter::focus() {
    if (!visible_ || !requireInteraction()) return;
#ifdef _WIN32
    if (!window_ || !visible_) return;
    auto window = static_cast<HWND>(window_);
    if (!explicitFocus_) previousForeground_ = GetForegroundWindow();
    if (SetForegroundWindow(window)) {
        explicitFocus_ = true;
        SetFocus(GetNextDlgTabItem(window, nullptr, FALSE));
    }
#endif
}

std::optional<NoticePlacement> RecordingNoticePresenter::place(NoticeRect work, int desiredHeight,
    int minimumHeight, const std::vector<NoticeRect>& protectedFrames, int dpi) {
    if (dpi <= 0 || dpi > 960 || desiredHeight < minimumHeight || minimumHeight <= 0) return std::nullopt;
    const auto scale = [dpi](int dip) { return (dip * dpi + 48) / 96; };
    const int edge = scale(8), inset = scale(14);
    const int width = std::min(scale(380), work.width - 2 * edge - 2 * inset);
    if (width < scale(220)) return std::nullopt;
    int y = work.y + edge;
    for (std::size_t attempt = 0; attempt <= protectedFrames.size(); ++attempt) {
        const int height = std::min(desiredHeight, work.y + work.height - edge - y - 2 * inset);
        if (height < minimumHeight) return std::nullopt;
        NoticeRect frame{work.x + work.width - edge - width - 2 * inset, y, width + 2 * inset, height + 2 * inset};
        int nextY = y;
        for (const auto& r : protectedFrames) {
            if (r.width > 0 && r.height > 0 && frame.x < r.x + r.width && r.x < frame.x + frame.width &&
                frame.y < r.y + r.height && r.y < frame.y + frame.height) nextY = std::max(nextY, r.y + r.height + edge);
        }
        if (nextY == y) return NoticePlacement{frame, width, height};
        y = nextY;
    }
    return std::nullopt;
}

#ifdef _WIN32
namespace {
constexpr COLORREF toColorRef(graf::windows::ShellColor color) noexcept {
    return RGB((color.rgb >> 16) & 0xFF, (color.rgb >> 8) & 0xFF, color.rgb & 0xFF);
}
COLORREF background(HWND window) {
    return highContrast() ? GetSysColor(COLOR_WINDOW)
        : toColorRef(GetPropW(window, kDark) ? graf::windows::ShellNoticePaletteTokens::backgroundDark
                                             : graf::windows::ShellNoticePaletteTokens::backgroundLight);
}
COLORREF foreground(HWND window) {
    return highContrast() ? GetSysColor(COLOR_WINDOWTEXT)
        : toColorRef(GetPropW(window, kDark) ? graf::windows::ShellNoticePaletteTokens::foregroundDark
                                             : graf::windows::ShellNoticePaletteTokens::foregroundLight);
}
COLORREF border(HWND window) {
    return highContrast() ? GetSysColor(COLOR_WINDOWTEXT)
        : toColorRef(GetPropW(window, kDark) ? graf::windows::ShellNoticePaletteTokens::borderDark
                                             : graf::windows::ShellNoticePaletteTokens::borderLight);
}
COLORREF secondaryFill(HWND window) {
    return highContrast() ? GetSysColor(COLOR_BTNFACE) : GetPropW(window, kDark) ? RGB(46, 49, 51) : RGB(239, 241, 244);
}
COLORREF closeFill(HWND window) {
    return highContrast() ? GetSysColor(COLOR_WINDOW) : GetPropW(window, kDark) ? RGB(42, 45, 48) : RGB(255, 255, 255);
}
void interaction(HWND window, RecordingNoticePresenter& presenter) {
    auto focus = GetFocus();
    presenter.setInteraction(cursorOverCard(window), focus == window || IsChild(window, focus), RecordingNoticePresenter::Clock::now());
}
constexpr wchar_t kButtonHoverProp[] = L"GrafNoticeBtnHover";

COLORREF stepColor(COLORREF color, int delta) noexcept {
    const auto clampByte = [](int v) noexcept -> BYTE {
        return static_cast<BYTE>(v < 0 ? 0 : (v > 255 ? 255 : v));
    };
    return RGB(
        clampByte(static_cast<int>(GetRValue(color)) + delta),
        clampByte(static_cast<int>(GetGValue(color)) + delta),
        clampByte(static_cast<int>(GetBValue(color)) + delta));
}

LRESULT CALLBACK buttonProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    auto old = reinterpret_cast<WNDPROC>(GetPropW(window, kButtonProc));
    const int ctrlId = GetDlgCtrlID(window);
    if (message == WM_SETCURSOR && LOWORD(lparam) == HTCLIENT && ctrlId != 200) {
        SetCursor(LoadCursorW(nullptr, IsWindowEnabled(window) ? IDC_HAND : IDC_ARROW));
        return TRUE;
    }
    if (message == WM_MOUSEMOVE && ctrlId != 200 && GetPropW(window, kButtonHoverProp) == nullptr) {
        SetPropW(window, kButtonHoverProp, reinterpret_cast<HANDLE>(1));
        TRACKMOUSEEVENT tme{};
        tme.cbSize = sizeof(tme);
        tme.dwFlags = TME_LEAVE;
        tme.hwndTrack = window;
        TrackMouseEvent(&tme);
        InvalidateRect(window, nullptr, FALSE);
    }
    if (message == WM_MOUSELEAVE && ctrlId != 200) {
        RemovePropW(window, kButtonHoverProp);
        InvalidateRect(window, nullptr, FALSE);
    }
    if (message == WM_PAINT && ctrlId == 201) {
        // Preserve the native BUTTON/BS_AUTOCHECKBOX role, check state and input;
        // paint a crisp rounded Fluent checkbox + label so dark cards never show Win95 chrome.
        const auto parent = GetParent(window);
        PAINTSTRUCT paint{}; const auto dc = BeginPaint(window, &paint);
        RECT rect{}; GetClientRect(window, &rect);
        const auto dpi = static_cast<int>(GetDpiForWindow(window));
        const auto scale = [dpi](int v) { return MulDiv(v, dpi ? dpi : 96, 96); };
        const bool dark = GetPropW(parent, kDark) != nullptr;
        const bool hc = highContrast();
        const bool checked = SendMessageW(window, BM_GETCHECK, 0, 0) == BST_CHECKED;
        const bool hovered = GetPropW(window, kButtonHoverProp) != nullptr;
        auto bgBrush = CreateSolidBrush(background(parent)); FillRect(dc, &rect, bgBrush); DeleteObject(bgBrush);
        const int box = scale(16);
        const int boxTop = scale(2);
        const COLORREF accent = hc ? GetSysColor(COLOR_HIGHLIGHT)
            : toColorRef(dark ? graf::windows::ShellNoticePaletteTokens::accentDark
                              : graf::windows::ShellNoticePaletteTokens::accentLight);
        const COLORREF boxFill = checked ? accent
            : hovered ? secondaryFill(parent) : background(parent);
        const COLORREF boxStroke = checked ? accent
            : hc ? GetSysColor(COLOR_WINDOWTEXT)
            : hovered ? accent : (dark ? RGB(126, 136, 152) : RGB(122, 132, 148));
        auto boxBrush = CreateSolidBrush(boxFill);
        auto boxPen = CreatePen(PS_SOLID, std::max(1, scale(1)), boxStroke);
        auto oldB = SelectObject(dc, boxBrush);
        auto oldP = SelectObject(dc, boxPen);
        RoundRect(dc, 0, boxTop, box, boxTop + box, scale(4), scale(4));
        if (checked) {
            auto checkPen = CreatePen(PS_SOLID, std::max(2, scale(2)),
                hc ? GetSysColor(COLOR_HIGHLIGHTTEXT) : RGB(255, 255, 255));
            SelectObject(dc, checkPen);
            MoveToEx(dc, scale(4), boxTop + scale(8), nullptr);
            LineTo(dc, scale(7), boxTop + scale(11));
            LineTo(dc, scale(12), boxTop + scale(5));
            SelectObject(dc, boxPen);
            DeleteObject(checkPen);
        }
        SelectObject(dc, oldP); SelectObject(dc, oldB);
        DeleteObject(boxPen); DeleteObject(boxBrush);
        auto font = reinterpret_cast<HFONT>(SendMessageW(window, WM_GETFONT, 0, 0));
        auto oldFont = SelectObject(dc, font);
        wchar_t text[1025]{}; GetWindowTextW(window, text, 1025);
        rect.left = box + scale(8);
        SetBkMode(dc, TRANSPARENT); SetTextColor(dc, foreground(parent));
        DrawTextW(dc, text, -1, &rect, DT_WORDBREAK | DT_NOPREFIX);
        if (GetFocus() == window) DrawFocusRect(dc, &rect);
        SelectObject(dc, oldFont); EndPaint(window, &paint); return 0;
    }
    if (message == WM_GETDLGCODE) return DLGC_WANTALLKEYS;
    if (message == WM_KEYDOWN) {
        const auto parent = GetParent(window);
        if (wparam == VK_ESCAPE) { SendMessageW(parent, WM_CLOSE, 0, 0); return 0; }
        if (wparam == VK_TAB) {
            SetFocus(GetNextDlgTabItem(parent, window, GetKeyState(VK_SHIFT) < 0)); return 0;
        }
        if ((wparam == VK_RETURN || wparam == VK_SPACE) && GetDlgCtrlID(window) != 200) {
            SendMessageW(window, BM_CLICK, 0, 0); return 0;
        }
    }
    // BM_CLICK on keydown is terminal; swallow keyup to avoid a second activation.
    if (message == WM_KEYUP && (wparam == VK_RETURN || wparam == VK_SPACE) && GetDlgCtrlID(window) != 200) return 0;
    if (message == WM_NCDESTROY) {
        RemovePropW(window, kButtonHoverProp);
        RemovePropW(window, kButtonProc);
    }
    const auto result = CallWindowProcW(old, window, message, wparam, lparam);
    if (message == WM_SETFOCUS || message == WM_KILLFOCUS || message == WM_MOUSEMOVE) {
        auto parent = GetParent(window);
        auto* presenter = reinterpret_cast<RecordingNoticePresenter*>(GetWindowLongPtrW(parent, GWLP_USERDATA));
        if (presenter) interaction(parent, *presenter);
    }
    return result;
}

bool animationsEnabled() {
    BOOL enabled = TRUE;
    return !SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, &enabled, 0) || enabled != FALSE;
}

COLORREF serviceColor(MeetingService service) {
    switch (service) {
    case MeetingService::generic: return RGB(98, 72, 213);
    case MeetingService::googleMeet: return RGB(0, 172, 71);
    case MeetingService::zoom: return RGB(45, 140, 255);
    case MeetingService::teams: return RGB(91, 95, 199);
    case MeetingService::telemost: return RGB(245, 183, 0);
    case MeetingService::konturTalk: return RGB(0, 168, 168);
    case MeetingService::telegram: return RGB(42, 171, 238);
    case MeetingService::mtsLink: return RGB(227, 6, 17);
    case MeetingService::saluteJazz: return RGB(33, 160, 56);
    }
    return RGB(98, 72, 213);
}

COLORREF serviceGlyphInk(MeetingService service) {
    return service == MeetingService::telemost ? RGB(28, 31, 32) : RGB(255, 255, 255);
}



void paintNoticeIcon(HDC dc, const NoticeContent& content, int x, int y, int size, bool dark, bool hc) {
    const auto s = [size](int v) { return MulDiv(v, size, 28); };
    if (content.kind == NoticeKind::shortRecording) {
        // Clean-room document silhouette + blue 'i' cutout badge (no square tile).
        const COLORREF docFill = hc ? GetSysColor(COLOR_WINDOWTEXT) : dark ? RGB(236, 238, 240) : RGB(56, 62, 70);
        const COLORREF lineInk = hc ? GetSysColor(COLOR_WINDOW) : dark ? RGB(42, 46, 50) : RGB(248, 249, 250);
        const COLORREF cardBg = hc ? GetSysColor(COLOR_WINDOW)
            : toColorRef(dark ? graf::windows::ShellNoticePaletteTokens::backgroundDark
                              : graf::windows::ShellNoticePaletteTokens::backgroundLight);
        auto docBrush = CreateSolidBrush(docFill);
        auto docPen = CreatePen(PS_SOLID, 1, docFill);
        auto oldB = SelectObject(dc, docBrush);
        auto oldP = SelectObject(dc, docPen);
        RoundRect(dc, x + s(2), y + s(2), x + s(19), y + s(24), s(4), s(4));
        auto linePen = CreatePen(PS_SOLID, std::max(1, s(2)), lineInk);
        SelectObject(dc, linePen);
        for (int row : {8, 12, 16}) {
            MoveToEx(dc, x + s(6), y + s(row), nullptr);
            LineTo(dc, x + s(row == 16 ? 12 : 15), y + s(row));
        }
        auto cutBrush = CreateSolidBrush(cardBg);
        auto cutPen = CreatePen(PS_SOLID, 1, cardBg);
        SelectObject(dc, cutBrush); SelectObject(dc, cutPen);
        Ellipse(dc, x + s(12), y + s(12), x + s(27), y + s(27));
        const COLORREF infoBlue = hc ? GetSysColor(COLOR_HIGHLIGHT) : RGB(29, 118, 242);
        auto blueBrush = CreateSolidBrush(infoBlue);
        auto bluePen = CreatePen(PS_SOLID, 1, infoBlue);
        SelectObject(dc, blueBrush); SelectObject(dc, bluePen);
        Ellipse(dc, x + s(14), y + s(14), x + s(25), y + s(25));
        const COLORREF iInk = hc ? GetSysColor(COLOR_HIGHLIGHTTEXT) : RGB(255, 255, 255);
        auto iBrush = CreateSolidBrush(iInk);
        auto iPen = CreatePen(PS_SOLID, 1, iInk);
        SelectObject(dc, iBrush); SelectObject(dc, iPen);
        Ellipse(dc, x + s(18), y + s(16), x + s(21), y + s(19));
        Rectangle(dc, x + s(19), y + s(20), x + s(21), y + s(24));
        SelectObject(dc, oldP); SelectObject(dc, oldB);
        DeleteObject(docBrush); DeleteObject(docPen); DeleteObject(linePen);
        DeleteObject(cutBrush); DeleteObject(cutPen); DeleteObject(blueBrush); DeleteObject(bluePen);
        DeleteObject(iBrush); DeleteObject(iPen);
        return;
    }
    COLORREF tileColor = RGB(98, 72, 213);
    COLORREF inkColor = RGB(255, 255, 255);
    if (content.kind == NoticeKind::meeting) {
        tileColor = hc ? GetSysColor(COLOR_HIGHLIGHT) : serviceColor(content.service);
        inkColor = hc ? GetSysColor(COLOR_HIGHLIGHTTEXT) : serviceGlyphInk(content.service);
    } else if (content.kind == NoticeKind::summaryReady) {
        tileColor = hc ? GetSysColor(COLOR_HIGHLIGHT) : dark ? RGB(26, 60, 44) : RGB(220, 252, 231);
        inkColor = hc ? GetSysColor(COLOR_HIGHLIGHTTEXT) : dark ? RGB(74, 222, 128) : RGB(22, 163, 74);
    } else if (content.kind == NoticeKind::problem) {
        tileColor = hc ? GetSysColor(COLOR_HIGHLIGHT) : dark ? RGB(72, 48, 16) : RGB(254, 243, 199);
        inkColor = hc ? GetSysColor(COLOR_HIGHLIGHTTEXT) : dark ? RGB(251, 191, 36) : RGB(217, 119, 6);
    } else {
        tileColor = hc ? GetSysColor(COLOR_HIGHLIGHT) : dark ? RGB(52, 42, 92) : RGB(237, 233, 254);
        inkColor = hc ? GetSysColor(COLOR_HIGHLIGHTTEXT) : dark ? RGB(196, 181, 253) : RGB(98, 72, 213);
    }
    auto tileBrush = CreateSolidBrush(tileColor);
    auto tilePen = CreatePen(PS_SOLID, 1, tileColor);
    auto oldB = SelectObject(dc, tileBrush);
    auto oldP = SelectObject(dc, tilePen);
    RoundRect(dc, x, y, x + size, y + size, s(8), s(8));
    auto inkBrush = CreateSolidBrush(inkColor);
    auto inkPen = CreatePen(PS_SOLID, std::max(1, s(2)), inkColor);
    SelectObject(dc, inkBrush); SelectObject(dc, inkPen);
    if (content.kind == NoticeKind::summaryReady) {
        MoveToEx(dc, x + s(8), y + s(14), nullptr);
        LineTo(dc, x + s(12), y + s(19));
        LineTo(dc, x + s(20), y + s(9));
    } else if (content.kind == NoticeKind::problem) {
        Rectangle(dc, x + s(13), y + s(7), x + s(15), y + s(16));
        Ellipse(dc, x + s(12), y + s(18), x + s(16), y + s(22));
    } else if (content.kind == NoticeKind::meeting) {
        if (content.service == MeetingService::generic) {
            SelectObject(dc, tileBrush);
            RoundRect(dc, x + s(7), y + s(8), x + s(21), y + s(21), s(3), s(3));
            SelectObject(dc, inkBrush);
            Rectangle(dc, x + s(7), y + s(8), x + s(21), y + s(12));
        } else if (content.service == MeetingService::telegram) {
            POINT tri[3] = {{x + s(7), y + s(14)}, {x + s(21), y + s(8)}, {x + s(16), y + s(21)}};
            Polygon(dc, tri, 3);
        } else if (content.service == MeetingService::teams) {
            Ellipse(dc, x + s(8), y + s(8), x + s(15), y + s(15));
            Ellipse(dc, x + s(15), y + s(10), x + s(21), y + s(16));
            RoundRect(dc, x + s(6), y + s(16), x + s(17), y + s(22), s(4), s(4));
            RoundRect(dc, x + s(14), y + s(17), x + s(22), y + s(22), s(3), s(3));
        } else {
            RoundRect(dc, x + s(6), y + s(9), x + s(18), y + s(19), s(4), s(4));
            POINT lens[3] = {{x + s(18), y + s(12)}, {x + s(23), y + s(9)}, {x + s(23), y + s(19)}};
            Polygon(dc, lens, 3);
        }
    } else {
        Ellipse(dc, x + s(10), y + s(10), x + s(18), y + s(18));
    }
    SelectObject(dc, oldP); SelectObject(dc, oldB);
    DeleteObject(tileBrush); DeleteObject(tilePen); DeleteObject(inkBrush); DeleteObject(inkPen);
}

struct ExitingState {
    int startX = 0, targetY = 0, outerWidth = 0, outerHeight = 0, inset = 0, dpi = 96;
    std::uint64_t startedMs = 0;
    HBITMAP snapshot = nullptr;
    void** ownerSlot = nullptr;
};

LRESULT CALLBACK exitingProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    auto* state = reinterpret_cast<ExitingState*>(GetWindowLongPtrW(window, GWLP_USERDATA));
    if (message == WM_PAINT && state && state->snapshot) {
        PAINTSTRUCT paint{};
        const auto dc = BeginPaint(window, &paint);
        if (auto mem = CreateCompatibleDC(dc)) {
            auto old = SelectObject(mem, state->snapshot);
            BitBlt(dc, 0, 0, state->outerWidth, state->outerHeight, mem, 0, 0, SRCCOPY);
            SelectObject(mem, old);
            DeleteDC(mem);
        }
        EndPaint(window, &paint);
        return 0;
    }
    if (message == WM_TIMER && wparam == kAnimTimer && state) {
        const double elapsed = static_cast<double>(GetTickCount64() - state->startedMs);
        const double t = std::clamp(elapsed / kExitDurationMs, 0.0, 1.0);
        const int offset = static_cast<int>(std::lround(easeInOut(t) * state->outerWidth));
        const int visibleWidth = std::max(1, state->outerWidth - offset);
        SetWindowPos(window, nullptr, state->startX + offset, state->targetY,
            state->outerWidth, state->outerHeight, SWP_NOACTIVATE | SWP_NOZORDER | SWP_NOSIZE);
        installClippedCardRegion(window, state->outerWidth - 2 * state->inset,
            state->outerHeight - 2 * state->inset, state->inset, state->dpi, visibleWidth);
        if (t >= 1.0) {
            KillTimer(window, kAnimTimer);
            DestroyWindow(window);
        }
        return 0;
    }
    if (message == WM_ERASEBKGND) return 1;
    if (message == WM_NCDESTROY) {
        RemovePropW(window, kExitingTag);
        KillTimer(window, kAnimTimer);
        SetWindowLongPtrW(window, GWLP_USERDATA, 0);
        if (state) {
            if (state->ownerSlot && *state->ownerSlot == window) *state->ownerSlot = nullptr;
            if (state->snapshot) DeleteObject(state->snapshot);
            delete state;
        }
        return 0;
    }
    return DefWindowProcW(window, message, wparam, lparam);
}

LRESULT CALLBACK cardProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    auto* presenter = reinterpret_cast<RecordingNoticePresenter*>(GetWindowLongPtrW(window, GWLP_USERDATA));
    try {
    if (message == WM_NCCREATE) {
        presenter = static_cast<RecordingNoticePresenter*>(reinterpret_cast<CREATESTRUCTW*>(lparam)->lpCreateParams);
        SetWindowLongPtrW(window, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(presenter));
    }
    if (message == WM_MOUSEACTIVATE) return MA_NOACTIVATE; // first click still delivered
    if (presenter && message == WM_CLOSE) { presenter->close(); return 0; }
    if (presenter && message == WM_COMMAND && HIWORD(wparam) == BN_CLICKED) {
        const auto id = LOWORD(wparam);
        if (reinterpret_cast<HWND>(lparam) != GetDlgItem(window, id)) return 0;
        if (id == 100) presenter->close();
        else if (id == 201) presenter->setRememberChoice(SendMessageW(GetDlgItem(window, 201), BM_GETCHECK, 0, 0) == BST_CHECKED);
        else if (id >= 101 && id <= 106) presenter->invoke(static_cast<NoticeAction>(id - 101));
        return 0;
    }
    if (presenter && message == WM_TIMER && wparam == kTick) { presenter->tick(RecordingNoticePresenter::Clock::now()); return 0; }
    if (presenter && message == WM_TIMER && wparam == kAnimTimer) { presenter->tick(RecordingNoticePresenter::Clock::now()); return 0; }
    if (presenter && message == WM_DPICHANGED) {
        PostMessageW(window, WM_APP + 74, 0, 0); return 0;
    }
    if (presenter && (message == WM_DISPLAYCHANGE || message == WM_SETTINGCHANGE || message == WM_APP + 74)) {
        presenter->reposition(); return 0;
    }
    if (presenter && message == WM_MOUSEMOVE) interaction(window, *presenter);
    if (message == WM_ERASEBKGND) return 1;
    if (message == WM_CTLCOLORSTATIC || message == WM_CTLCOLOREDIT || message == WM_CTLCOLORBTN) {
        const auto dc = reinterpret_cast<HDC>(wparam);
        SetTextColor(dc, foreground(window)); SetBkColor(dc, background(window));
        return reinterpret_cast<LRESULT>(GetPropW(window, kBrush));
    }
    if (message == WM_PAINT) {
        PAINTSTRUCT paint{}; const auto dc = BeginPaint(window, &paint);
        RECT area{}; GetClientRect(window, &area);
        const auto dpi = GetDpiForWindow(window);
        const auto scale = [dpi](int value) { return MulDiv(value, static_cast<int>(dpi ? dpi : 96), 96); };
        const bool dark = GetPropW(window, kDark) != nullptr;
        const bool hc = highContrast();
        const COLORREF cardStroke = border(window);
        auto brush = CreateSolidBrush(background(window));
        auto pen = CreatePen(PS_SOLID, 1, cardStroke);
        auto oldBrush = SelectObject(dc, brush); auto oldPen = SelectObject(dc, pen);
        const int inset = scale(14);
        RoundRect(dc, inset, inset, area.right - inset, area.bottom - inset, scale(32), scale(32));
        if (presenter) {
            const auto& content = presenter->content();
            if (content.kind == NoticeKind::meeting && !hc) {
                auto stripeBrush = CreateSolidBrush(serviceColor(content.service));
                auto stripePen = CreatePen(PS_SOLID, 1, serviceColor(content.service));
                SelectObject(dc, stripeBrush); SelectObject(dc, stripePen);
                RoundRect(dc, inset + scale(5), inset + scale(14), inset + scale(8),
                    area.bottom - inset - scale(14), scale(3), scale(3));
                SelectObject(dc, oldPen); SelectObject(dc, oldBrush);
                DeleteObject(stripeBrush); DeleteObject(stripePen);
            }
            const int iconX = inset + scale(content.kind == NoticeKind::meeting ? 14 : 12);
            const int iconY = inset + scale(12);
            paintNoticeIcon(dc, content, iconX, iconY, scale(28), dark, hc);
        }
        SelectObject(dc, oldPen); SelectObject(dc, oldBrush);
        DeleteObject(pen); DeleteObject(brush); EndPaint(window, &paint); return 0;
    }
    if (message == WM_DRAWITEM) {
        const auto* item = reinterpret_cast<DRAWITEMSTRUCT*>(lparam);
        if (item->CtlType != ODT_BUTTON) return FALSE;
        auto rect = item->rcItem;
        const auto dpi = GetDpiForWindow(window);
        const auto scale = [dpi](int value) { return MulDiv(value, static_cast<int>(dpi ? dpi : 96), 96); };
        const bool dark = GetPropW(window, kDark) != nullptr;
        const bool hc = highContrast();
        const bool primary = item->CtlID == 101 || item->CtlID == 103 || item->CtlID == 105;
        const bool isGhost = item->CtlID == 106;
        const bool isClose = item->CtlID == 100;
        const bool isHovered = GetPropW(item->hwndItem, kButtonHoverProp) != nullptr;
        const bool isPressed = (item->itemState & ODS_SELECTED) != 0;
        const bool isDisabled = (item->itemState & ODS_DISABLED) != 0;
        const auto cardBg = background(window);
        COLORREF fill = isClose ? (dark ? RGB(42, 45, 48) : closeFill(window))
            : isGhost ? (isHovered && !hc ? secondaryFill(window) : cardBg)
            : primary ? (hc ? GetSysColor(COLOR_HIGHLIGHT)
                            : toColorRef(dark ? graf::windows::ShellNoticePaletteTokens::accentDark
                                              : graf::windows::ShellNoticePaletteTokens::accentLight))
            : secondaryFill(window);
        if (!hc && !isDisabled) {
            if (isPressed) fill = stepColor(fill, dark ? -12 : -18);
            else if (isHovered && !isGhost) fill = stepColor(fill, primary ? (dark ? 10 : -14) : (dark ? 14 : -10));
        } else if (!hc && isDisabled) {
            fill = RGB((GetRValue(fill) + GetRValue(cardBg)) / 2,
                       (GetGValue(fill) + GetGValue(cardBg)) / 2,
                       (GetBValue(fill) + GetBValue(cardBg)) / 2);
        }
        const auto strokeColor = (hc || isGhost) ? border(window)
            : (isClose && dark) ? RGB(58, 61, 63)
            : fill;
        const auto ink = isDisabled ? (hc ? GetSysColor(COLOR_GRAYTEXT) : RGB(140, 145, 155))
            : primary ? (hc ? GetSysColor(COLOR_HIGHLIGHTTEXT) : RGB(255, 255, 255))
            : foreground(window);
        if (isClose) {
            const bool revealed = hc || GetPropW(window, kCloseRevealProp) != nullptr ||
                (item->itemState & ODS_FOCUS) || GetFocus() == item->hwndItem;
            if (!revealed) {
                if (auto bgBrush = CreateSolidBrush(cardBg)) {
                    FillRect(item->hDC, &item->rcItem, bgBrush);
                    DeleteObject(bgBrush);
                }
                return TRUE;
            }
        }
        if (auto bgBrush = CreateSolidBrush(cardBg)) {
            FillRect(item->hDC, &item->rcItem, bgBrush);
            DeleteObject(bgBrush);
        }
        auto brush = CreateSolidBrush(fill); auto pen = CreatePen(PS_SOLID, std::max(1, scale(1)), strokeColor);
        auto oldBrush = SelectObject(item->hDC, brush); auto oldPen = SelectObject(item->hDC, pen);
        if (isClose) {
            InflateRect(&rect, -scale(4), -scale(4)); // 20 DIP circle inside 28 DIP hit target
            Ellipse(item->hDC, rect.left, rect.top, rect.right, rect.bottom);
            auto glyphPen = CreatePen(PS_SOLID, std::max(1, scale(1)), ink);
            SelectObject(item->hDC, glyphPen);
            const int a = scale(10), b = scale(18);
            MoveToEx(item->hDC, a, a, nullptr); LineTo(item->hDC, b, b);
            MoveToEx(item->hDC, b, a, nullptr); LineTo(item->hDC, a, b);
            SelectObject(item->hDC, pen); DeleteObject(glyphPen);
        } else {
            const int corner = isGhost ? scale(20) : scale(16);
            RoundRect(item->hDC, rect.left, rect.top, rect.right, rect.bottom, corner, corner);
            wchar_t label[1025]{};
            GetWindowTextW(item->hwndItem, label, 1025);
            auto font = reinterpret_cast<HFONT>(SendMessageW(item->hwndItem, WM_GETFONT, 0, 0));
            auto oldFont = SelectObject(item->hDC, font);
            SetBkMode(item->hDC, TRANSPARENT); SetTextColor(item->hDC, ink);
            InflateRect(&rect, -scale(12), -scale(6));
            RECT measured = rect;
            const int textHeight = DrawTextW(item->hDC, label, -1, &measured,
                DT_CALCRECT | DT_CENTER | DT_WORDBREAK | DT_NOPREFIX);
            const int boxHeight = rect.bottom - rect.top;
            if (textHeight > 0 && textHeight < boxHeight) {
                const int offset = (boxHeight - textHeight) / 2;
                rect.top += offset;
                rect.bottom = rect.top + textHeight;
            }
            DrawTextW(item->hDC, label, -1, &rect, DT_CENTER | DT_WORDBREAK | DT_NOPREFIX);
            SelectObject(item->hDC, oldFont);
        }
        if ((item->itemState & ODS_FOCUS) || GetFocus() == item->hwndItem) {
            auto focusRect = item->rcItem;
            InflateRect(&focusRect, -scale(2), -scale(2));
            DrawFocusRect(item->hDC, &focusRect);
        }
        SelectObject(item->hDC, oldPen); SelectObject(item->hDC, oldBrush);
        DeleteObject(pen); DeleteObject(brush); return TRUE;
    }
    if (message == WM_DESTROY) {
        RemovePropW(window, kBrush);
        RemovePropW(window, kDark);
        RemovePropW(window, kCloseRevealProp);
        KillTimer(window, kTick);
        KillTimer(window, kAnimTimer);
    }
    return DefWindowProcW(window, message, wparam, lparam);
    } catch (...) {
        // No C++ exception may cross the native window-procedure boundary.
        if (presenter) presenter->dismiss();
        return 0;
    }
}
bool wireControl(HWND child) {
    const auto old = GetWindowLongPtrW(child, GWLP_WNDPROC);
    if (!SetPropW(child, kButtonProc, reinterpret_cast<HANDLE>(old))) return false;
    SetLastError(ERROR_SUCCESS);
    return SetWindowLongPtrW(child, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(buttonProc)) != 0 || GetLastError() == ERROR_SUCCESS;
}
bool setTextIfChanged(HWND control, const std::wstring& text) {
    const auto length = GetWindowTextLengthW(control);
    std::wstring previous(static_cast<std::size_t>(length) + 1, L'\0');
    GetWindowTextW(control, previous.data(), length + 1); previous.resize(static_cast<std::size_t>(length));
    return previous == text || SetWindowTextW(control, text.c_str()) != FALSE;
}
}

bool RecordingNoticePresenter::createWindow() {
    destroyExitingWindow();
    WNDCLASSEXW cls{}; cls.cbSize = sizeof(cls); cls.lpfnWndProc = cardProc;
    cls.hInstance = GetModuleHandleW(nullptr); cls.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    cls.lpszClassName = kClass;
    if (!RegisterClassExW(&cls) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return false;
    POINT cursor{};
    auto monitor = GetCursorPos(&cursor) ? MonitorFromPoint(cursor, MONITOR_DEFAULTTONULL) : nullptr;
    if (!monitor) monitor = MonitorFromPoint(POINT{0, 0}, MONITOR_DEFAULTTOPRIMARY);
    MONITORINFO info{}; info.cbSize = sizeof(info);
    if (!monitor || !GetMonitorInfoW(monitor, &info)) return false;
    selectedMonitor_ = monitor;
    const std::wstring windowTitle(AppStrings::Text(StringId::NoticeWindowTitle));
    auto window = CreateWindowExW(WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_CONTROLPARENT,
        kClass, windowTitle.c_str(), WS_POPUP | WS_CLIPCHILDREN, info.rcWork.left, info.rcWork.top,
        1, 1, nullptr, nullptr, cls.hInstance, this);
    if (!window) return false;
    window_ = window;
    closeRevealed_ = false;
    const auto control = [&](const wchar_t* type, const wchar_t* text, DWORD style, int id) {
        auto child = CreateWindowExW(0, type, text, WS_CHILD | style, 0, 0, 1, 1, window,
            reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)), cls.hInstance, nullptr);
        return child && wireControl(child);
    };
    // Create once, initially hidden. Native controls retain accessible names,
    // roles, checkbox state, selection and keyboard scroll support.
    const std::wstring closeButtonText(AppStrings::Text(StringId::NoticeCloseButtonA11y));
    bool ok = control(L"BUTTON", closeButtonText.c_str(), WS_TABSTOP | BS_OWNERDRAW, 100) &&
        control(L"EDIT", L"", WS_TABSTOP | ES_READONLY | ES_MULTILINE | ES_AUTOVSCROLL | WS_VSCROLL, 200) &&
        control(L"BUTTON", L"", WS_TABSTOP | BS_AUTOCHECKBOX | BS_MULTILINE, 201);
    for (int id = 101; ok && id <= 106; ++id) ok = control(L"BUTTON", L"", WS_TABSTOP | BS_OWNERDRAW, id);
    if (!ok || !updateWindow()) { destroyWindow(); return false; }
    return true;
}

bool RecordingNoticePresenter::updateWindow() {
    if (updatingWindow_) return true;
    updatingWindow_ = true;
    struct Updating { bool& value; ~Updating() { value = false; } } updating{updatingWindow_};
    auto window = static_cast<HWND>(window_);
    if (!window || !IsWindow(window)) return false;
    // Call user/domain providers before acquiring GDI resources; an exception
    // is a presentation failure, not a leak or permission to overlap Stop.
    auto protectedFrames = protectedFramesProvider ? protectedFramesProvider() : std::vector<NoticeRect>{};
    if (protectedFrames.size() > 64) return false;
    MONITORINFO info{}; info.cbSize = sizeof(info);
    auto monitor = static_cast<HMONITOR>(selectedMonitor_);
    if (!monitor || !GetMonitorInfoW(monitor, &info)) {
        monitor = MonitorFromPoint(POINT{0, 0}, MONITOR_DEFAULTTOPRIMARY);
        if (!monitor || !GetMonitorInfoW(monitor, &info)) return false;
        selectedMonitor_ = monitor;
    }
    // The first invisible placement associates the window with the chosen monitor.
    if (!IsWindowVisible(window)) {
        if (!SetWindowPos(window, nullptr, info.rcWork.left, info.rcWork.top, 1, 1, SWP_NOACTIVATE | SWP_NOZORDER)) return false;
    }
    const auto dpi = GetDpiForWindow(window);
    const auto scale = [dpi](int value) { return MulDiv(value, static_cast<int>(dpi ? dpi : 96), 96); };
    NONCLIENTMETRICSW metrics{}; metrics.cbSize = sizeof(metrics);
    if (!SystemParametersInfoForDpi(SPI_GETNONCLIENTMETRICS, sizeof(metrics), &metrics, 0, dpi ? dpi : 96)) return false;
    DWORD textScale = 100, bytes = sizeof(textScale);
    if (RegGetValueW(HKEY_CURRENT_USER, L"Software\\Microsoft\\Accessibility", L"TextScaleFactor",
        RRF_RT_REG_DWORD, nullptr, &textScale, &bytes) != ERROR_SUCCESS) textScale = 100;
    textScale = std::clamp<DWORD>(textScale, 100, 225);
    const int fontHeight = std::max(static_cast<int>(std::abs(metrics.lfMessageFont.lfHeight)), MulDiv(scale(14), static_cast<int>(textScale), 100));
    metrics.lfMessageFont.lfHeight = -fontHeight;
    auto font = CreateFontIndirectW(&metrics.lfMessageFont);
    if (!font) return false;
    auto oldFont = static_cast<HFONT>(font_); font_ = font;
    if (!themeExplicit_) {
        DWORD light = 1, size = sizeof(light);
        if (RegGetValueW(HKEY_CURRENT_USER, L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
            L"AppsUseLightTheme", RRF_RT_REG_DWORD, nullptr, &light, &size) == ERROR_SUCCESS) dark_ = light == 0;
    }
    if (dark_) SetPropW(window, kDark, reinterpret_cast<HANDLE>(1)); else RemovePropW(window, kDark);
    auto brush = CreateSolidBrush(background(window));
    if (!brush) { font_ = oldFont; DeleteObject(font); return false; }
    auto oldBrush = static_cast<HBRUSH>(background_);
    if (!SetPropW(window, kBrush, brush)) { font_ = oldFont; DeleteObject(font); DeleteObject(brush); return false; }
    background_ = brush;
    for (int id : {100, 200, 201, 101, 102, 103, 104, 105, 106})
        SendMessageW(GetDlgItem(window, id), WM_SETFONT, reinterpret_cast<WPARAM>(font), FALSE);
    const NoticeRect work{info.rcWork.left, info.rcWork.top,
        info.rcWork.right - info.rcWork.left, info.rcWork.bottom - info.rcWork.top};
    const int width = std::min(scale(380), work.width - scale(44));
    const int padding = scale(12), gap = scale(8), inset = scale(14);
    const int iconLead = scale(content_.kind == NoticeKind::meeting ? 48 : 44);
    const bool inlineShort = content_.kind == NoticeKind::shortRecording && content_.buttons.size() == 1;
    const auto dc = GetDC(window);
    if (!dc) { if (oldFont) DeleteObject(oldFont); if (oldBrush) DeleteObject(oldBrush); return false; }
    const auto savedFont = SelectObject(dc, font);
    const auto measure = [&](const std::wstring& text, int available) {
        if (text.empty()) return 0;
        RECT rect{0, 0, std::max(1, available), 0};
        DrawTextW(dc, text.c_str(), -1, &rect, DT_CALCRECT | DT_WORDBREAK | DT_NOPREFIX | DT_EDITCONTROL);
        return static_cast<int>(rect.bottom);
    };
    const auto body = content_.title.empty() ? content_.body :
        content_.body.empty() ? content_.title : content_.title + L"\r\n" + content_.body;
    std::vector<int> buttonWidths, buttonHeights;
    int totalWidth = 0;
    for (const auto& button : content_.buttons) {
        SIZE size{};
        GetTextExtentPoint32W(dc, button.title.c_str(), static_cast<int>(button.title.size()), &size);
        buttonWidths.push_back(static_cast<int>(size.cx) + 2 * padding);
        totalWidth += buttonWidths.back();
    }
    if (!buttonWidths.empty()) totalWidth += static_cast<int>(buttonWidths.size() - 1) * gap;
    const int inlineBtnWidth = inlineShort && !buttonWidths.empty() ? buttonWidths[0] : 0;
    const bool sideBySideShort = inlineShort && (width - iconLead - padding - gap - inlineBtnWidth) >= scale(140);
    const int textWidth = std::max(scale(80), width - iconLead - padding - (sideBySideShort ? inlineBtnWidth + gap : 0));
    int textHeight = std::max(scale(28), measure(body, textWidth));
    const int checkboxHeight = content_.checkboxTitle.empty() ? 0 : std::max(scale(24), measure(content_.checkboxTitle, width - 2 * padding - scale(24)));
    const bool vertical = !sideBySideShort && totalWidth > width - 2 * padding;
    int actionsHeight = 0;
    for (std::size_t i = 0; i < content_.buttons.size(); ++i) {
        const int h = std::max(scale(32), measure(content_.buttons[i].title,
            (vertical ? width - 2 * padding : buttonWidths[i]) - 2 * padding) + scale(12));
        buttonHeights.push_back(h);
        actionsHeight = vertical ? actionsHeight + h + (i ? gap : 0) : std::max(actionsHeight, h);
    }
    const int contentHeight = sideBySideShort ? std::max(textHeight, buttonHeights[0]) : textHeight;
    const int controlsHeight = sideBySideShort ? 0 : ((checkboxHeight ? gap + checkboxHeight : 0) + (actionsHeight ? gap + actionsHeight : 0));
    const int desired = std::max(scale(52), 2 * padding + contentHeight + controlsHeight);
    const int minRow = sideBySideShort ? std::max(std::min(textHeight, fontHeight + scale(4)), buttonHeights[0]) : std::min(textHeight, fontHeight + scale(4));
    const int minimum = 2 * padding + minRow + controlsHeight;
    auto placement = place(work, desired, std::max(scale(44), minimum), protectedFrames, static_cast<int>(dpi ? dpi : 96));
    SelectObject(dc, savedFont); ReleaseDC(window, dc);
    if (!placement) { if (oldFont) DeleteObject(oldFont); if (oldBrush) DeleteObject(oldBrush); return false; }
    const int visibleTextHeight = placement->cardHeight - 2 * padding - controlsHeight;
    const bool scrolls = textHeight > visibleTextHeight;
    const auto layout = [&](int id, int x, int y, int w, int h, bool show) {
        auto child = GetDlgItem(window, id);
        SendMessageW(child, WM_SETFONT, reinterpret_cast<WPARAM>(font), FALSE);
        return SetWindowPos(child, nullptr, x, y, w, h, SWP_NOACTIVATE | SWP_NOZORDER |
            (show ? SWP_SHOWWINDOW : SWP_HIDEWINDOW)) != FALSE;
    };
    bool ok = setTextIfChanged(GetDlgItem(window, 200), body);
    auto textStyle = GetWindowLongPtrW(GetDlgItem(window, 200), GWL_STYLE);
    SetWindowLongPtrW(GetDlgItem(window, 200), GWL_STYLE, scrolls ? textStyle | WS_TABSTOP : textStyle & ~WS_TABSTOP);
    ShowScrollBar(GetDlgItem(window, 200), SB_VERT, scrolls);
    const bool showClose = closeRevealed_ || highContrast();
    ok = layout(100, 0, 0, scale(28), scale(28), showClose) &&
        layout(200, inset + iconLead, inset + padding, textWidth, std::max(1, visibleTextHeight), !body.empty()) && ok;
    ok = setTextIfChanged(GetDlgItem(window, 201), content_.checkboxTitle) && ok;
    SendMessageW(GetDlgItem(window, 201), BM_SETCHECK, content_.rememberChoice ? BST_CHECKED : BST_UNCHECKED, 0);
    int y = inset + padding + visibleTextHeight;
    if (checkboxHeight) y += gap;
    ok = layout(201, inset + padding, y, width - 2 * padding, std::max(1, checkboxHeight), checkboxHeight != 0) && ok;
    y += checkboxHeight;
    if (actionsHeight && !sideBySideShort) y += gap;
    int x = inset + width - padding - totalWidth;
    // Z-order defines native Tab order: close, text, checkbox, secondary, primary.
    HWND previousControl = HWND_TOP;
    for (int id : {100, 200, 201}) {
        auto control = GetDlgItem(window, id);
        ok = SetWindowPos(control, previousControl, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE) && ok;
        previousControl = control;
    }
    HWND previous = GetDlgItem(window, 201);
    for (int id = 101; id <= 106; ++id) {
        const bool offered = std::any_of(content_.buttons.begin(), content_.buttons.end(), [id](const auto& button) {
            return 101 + static_cast<int>(button.action) == id;
        });
        if (!offered) ShowWindow(GetDlgItem(window, id), SW_HIDE);
    }
    for (std::size_t i = 0; i < content_.buttons.size(); ++i) {
        const auto& button = content_.buttons[i];
        auto child = GetDlgItem(window, 101 + static_cast<int>(button.action));
        EnableWindow(child, !actionPending_);
        ok = setTextIfChanged(child, button.title) && ok;
        if (sideBySideShort) {
            const int h = buttonHeights[i];
            const int bx = inset + width - padding - inlineBtnWidth;
            const int by = inset + (placement->cardHeight - h) / 2;
            ok = layout(101 + static_cast<int>(button.action), bx, by, inlineBtnWidth, h, true) && ok;
        } else {
            const int h = vertical ? buttonHeights[i] : actionsHeight;
            ok = layout(101 + static_cast<int>(button.action), vertical ? inset + padding : x, y,
                vertical ? width - 2 * padding : buttonWidths[i], h, true) && ok;
            if (vertical) y += h + gap; else x += buttonWidths[i] + gap;
        }
        ok = SetWindowPos(child, previous, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE) && ok;
        previous = child;
    }
    const auto& frame = placement->frame;
    targetX_ = frame.x; targetY_ = frame.y;
    cardOuterWidth_ = frame.width; cardOuterHeight_ = frame.height;
    installClippedCardRegion(window, width, placement->cardHeight, inset, static_cast<int>(dpi ? dpi : 96),
        animatingIn_ ? animClipWidth_ : 0, showClose);
    if (!animatingIn_) {
        ok = SetWindowPos(window, HWND_TOPMOST, frame.x, frame.y, frame.width, frame.height, SWP_NOACTIVATE) && ok;
    }
    if (oldFont) DeleteObject(oldFont);
    if (oldBrush) DeleteObject(oldBrush);
    RedrawWindow(window, nullptr, nullptr, RDW_INVALIDATE | RDW_ALLCHILDREN);
    return ok;
}
bool RecordingNoticePresenter::showWindow() {
    auto window = static_cast<HWND>(window_);
    if (!window) return false;
    // Claim may have moved Stop or changed the work area. Revalidate while hidden.
    if (!updateWindow()) return false;
    if (!requireInteraction()) return false;
    const bool slide = animationsEnabled();
    if (slide) {
        const auto dpi = static_cast<int>(GetDpiForWindow(window));
        const int inset = MulDiv(14, dpi ? dpi : 96, 96);
        enterStartedMs_ = GetTickCount64();
        animatingIn_ = true;
        animClipWidth_ = 1;
        SetWindowPos(window, HWND_TOPMOST, targetX_ + cardOuterWidth_, targetY_,
            cardOuterWidth_, cardOuterHeight_, SWP_NOACTIVATE);
        installClippedCardRegion(window, cardOuterWidth_ - 2 * inset,
            cardOuterHeight_ - 2 * inset, inset, dpi ? dpi : 96, 1, closeRevealed_ || highContrast());
    } else {
        animatingIn_ = false;
        animClipWidth_ = 0;
    }
    ShowWindow(window, SW_SHOWNOACTIVATE);
    if (!IsWindowVisible(window) || IsIconic(window)) return false;
    if (!requireInteraction()) return false;
    if (!SetTimer(window, kTick, 100, nullptr)) return false;
    if (slide) SetTimer(window, kAnimTimer, 16, nullptr);
    NotifyWinEvent(EVENT_SYSTEM_ALERT, window, OBJID_CLIENT, CHILDID_SELF);
    return true;
}
void RecordingNoticePresenter::destroyExitingWindow() {
    auto hwnd = static_cast<HWND>(exitingWindow_);
    exitingWindow_ = nullptr;
    if (hwnd && IsWindow(hwnd) && GetPropW(hwnd, kExitingTag) == this) {
        if (auto* state = reinterpret_cast<ExitingState*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA)))
            state->ownerSlot = nullptr;
        KillTimer(hwnd, kAnimTimer);
        ShowWindow(hwnd, SW_HIDE);
        DestroyWindow(hwnd);
    }
}
void RecordingNoticePresenter::destroyWindow(bool allowExitAnimation) {
    auto window = static_cast<HWND>(window_);
    auto previous = static_cast<HWND>(previousForeground_);
    const bool restore = explicitFocus_ && window && GetForegroundWindow() == window;
    const bool wasAnimatingIn = animatingIn_;
    const bool wasCloseRevealed = closeRevealed_ || highContrast();
    window_ = nullptr; selectedMonitor_ = nullptr; previousForeground_ = nullptr;
    explicitFocus_ = false; animatingIn_ = false; animClipWidth_ = 0; closeRevealed_ = false;
    if (!allowExitAnimation) destroyExitingWindow();
    if (window) {
        SetWindowLongPtrW(window, GWLP_USERDATA, 0);
        KillTimer(window, kTick);
        KillTimer(window, kAnimTimer);
        // Snapshot into a childless WS_EX_LAYERED | WS_EX_TRANSPARENT ghost window
        // so the real window and child buttonProc controls destroy immediately.
        if (allowExitAnimation && !wasAnimatingIn && animationsEnabled() && IsWindowVisible(window)) {
            RECT rect{}; GetWindowRect(window, &rect);
            const int w = rect.right - rect.left, h = rect.bottom - rect.top;
            const auto dpi = static_cast<int>(GetDpiForWindow(window));
            const int inset = MulDiv(14, dpi ? dpi : 96, 96);
            if (w > 2 * inset && h > 2 * inset) {
                WNDCLASSEXW exitCls{}; exitCls.cbSize = sizeof(exitCls);
                exitCls.lpfnWndProc = exitingProc;
                exitCls.hInstance = GetModuleHandleW(nullptr);
                exitCls.lpszClassName = kExitingClass;
                if (RegisterClassExW(&exitCls) || GetLastError() == ERROR_CLASS_ALREADY_EXISTS) {
                    HDC screen = GetDC(window);
                    HDC mem = screen ? CreateCompatibleDC(screen) : nullptr;
                    HBITMAP bmp = screen ? CreateCompatibleBitmap(screen, w, h) : nullptr;
                    bool captured = false;
                    if (mem && bmp) {
                        auto oldBmp = SelectObject(mem, bmp);
                        captured = PrintWindow(window, mem, PW_RENDERFULLCONTENT) != FALSE;
                        if (!captured) captured = BitBlt(mem, 0, 0, w, h, screen, 0, 0, SRCCOPY) != FALSE;
                        SelectObject(mem, oldBmp);
                    }
                    if (mem) DeleteDC(mem);
                    if (screen) ReleaseDC(window, screen);
                    if (captured) {
                        destroyExitingWindow();
                        HWND ghost = CreateWindowExW(
                            WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_TRANSPARENT,
                            kExitingClass, L"", WS_POPUP, rect.left, rect.top, w, h, nullptr, nullptr, exitCls.hInstance, nullptr);
                        auto* state = ghost ? new (std::nothrow) ExitingState{
                            rect.left, rect.top, w, h, inset, dpi ? dpi : 96, GetTickCount64(), bmp, &exitingWindow_
                        } : nullptr;
                        if (ghost && state) {
                            SetLayeredWindowAttributes(ghost, 0, 255, LWA_ALPHA);
                            SetWindowLongPtrW(ghost, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(state));
                            SetPropW(ghost, kExitingTag, this);
                            installClippedCardRegion(ghost, w - 2 * inset, h - 2 * inset, inset, dpi ? dpi : 96, w, wasCloseRevealed);
                            ShowWindow(ghost, SW_SHOWNOACTIVATE);
                            if (SetTimer(ghost, kAnimTimer, 16, nullptr) != 0) {
                                exitingWindow_ = ghost;
                                bmp = nullptr;
                            } else {
                                DestroyWindow(ghost);
                                bmp = nullptr;
                            }
                        } else {
                            if (ghost) DestroyWindow(ghost);
                            delete state;
                        }
                    }
                    if (bmp) DeleteObject(bmp);
                }
            }
        }
        ShowWindow(window, SW_HIDE);
        DestroyWindow(window);
    }
    if (font_) DeleteObject(static_cast<HFONT>(font_));
    if (background_) DeleteObject(static_cast<HBRUSH>(background_));
    font_ = nullptr; background_ = nullptr;
    if (restore && previous && IsWindow(previous)) SetForegroundWindow(previous);
}
#endif
} // namespace graf::windows
