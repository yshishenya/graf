#ifdef _WIN32

#include <windows.h>
// Project headers can include WinUI: remove Win32 aliases before any of them.
#ifdef GetClassName
#undef GetClassName
#endif
#ifdef GetCurrentTime
#undef GetCurrentTime
#endif

#include "Audio/RecordingAudioTimeline.h"
#include "Audio/SystemMicrophoneMute.h"
#include "Audio/WasapiEndpointEnumerator.h"
#include "Capture/WindowsCaptureSessionController.h"
#include "Diagnostics/MetadataSafeDiagnostics.h"
#include "MeetingDetection/AutomaticRecordingPolicy.h"
#include "MeetingDetection/MeetingTargetRegistrySync.h"
#include "MeetingDetection/MeetingDetectionTelemetrySync.h"
#include "MeetingDetection/WindowsBrowserExtensionBridge.h"
#include "Permissions/WindowsReadinessGate.h"
#include "Recording/V5LocalRecordingWriter.h"
#include "Recording/NativeCapture.h"
#include "Recording/LocalRecordingPackage.h"
#include "Storage/AtomicFileStore.h"
#include "Support/AppStrings.h"
#include "Shell/CabinetWindow.h"
#include "Shell/FloatingRecordingPill.h"
#include "Shell/GlobalMicrophoneHotkey.h"
#include "Shell/WindowChrome.h"
#include "Shell/WindowsTray.h"
#include "Shell/WindowsAppUpdateController.h"
#include "Shell/WindowsOnboardingState.h"
#include "Shell/WindowsPermissionCompanion.h"
#include "Shell/ShellClosePolicy.h"
#include "Shell/MainWindowPlacement.h"
#include "Shell/AutomaticRecordingPrompt.h"
#include "Shell/MicrophoneConsentKey.h"
#include "Shell/RecordingNoticePresenter.h"
#include "Shell/RecordingOutcomeText.h"
#include "Shell/ShellPalette.h"
#include "Upload/DesktopUploadQueueService.h"
#include "Upload/DesktopUploadRecoveryScheduler.h"
#include "Upload/DesktopApiClient.h"
#include "Upload/DesktopHttpTransport.h"
#include "Upload/ProductAttributionHandoff.h"
#include "Shell/MeetingReminderPresenter.h"
#include "Shell/CalendarNativeLauncher.h"
#include "Shell/CalendarMeetingOpener.h"
#include "Web/AgentConnectorsService.h"
#include "Web/ExportSavePanel.h"
#include "Web/NativeSettingsBridge.h"
#include "Web/WorkspaceZoom.h"
#include "App/GrafAppActivation.h"
#include "App/GrafAppSecondaryWindows.h"
#include "App/GrafAppWidgets.h"
#include "../Native/GrafAEC3/GrafAEC3WebRtcAdapter.h"

#include <knownfolders.h>
#include <combaseapi.h>
#include <shlobj.h>
#include <shellapi.h>
#include <winreg.h>

#include <winrt/Microsoft.UI.h>
#include <winrt/Microsoft.UI.Xaml.h>
#include <winrt/Microsoft.UI.Xaml.Controls.h>
#include <winrt/Microsoft.UI.Xaml.Controls.Primitives.h>
#include <winrt/Microsoft.UI.Xaml.Documents.h>
#include <winrt/Microsoft.UI.Xaml.Input.h>
#include <winrt/Microsoft.UI.Xaml.Automation.h>
#include <winrt/Microsoft.UI.Xaml.Automation.Peers.h>
#include <winrt/Microsoft.UI.Xaml.Media.h>
#include <winrt/Microsoft.UI.Xaml.Markup.h>
#include <winrt/Microsoft.UI.Xaml.XamlTypeInfo.h>
#include <winrt/Microsoft.UI.Dispatching.h>
#include <winrt/Microsoft.UI.Windowing.h>
#include <winrt/Microsoft.Windows.AppLifecycle.h>
#include <winrt/Windows.ApplicationModel.Activation.h>
#include <winrt/Windows.ApplicationModel.h>
#include <winrt/Windows.ApplicationModel.DataTransfer.h>
#include <appmodel.h>

#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Graphics.h>
#include <winrt/Windows.System.Profile.h>
#include <winrt/Windows.System.h>
#include <winrt/Windows.Storage.h>
#include <winrt/Windows.Data.Json.h>
#include <winrt/Windows.UI.h>
#include <winrt/Windows.UI.Text.h>
#include <winrt/Windows.UI.Xaml.Interop.h>

#include <mfapi.h>
#include <mftransform.h>

#include <chrono>
#include <filesystem>
#include <fstream>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <ctime>
#include <cwchar>
#include <iterator>
#include <limits>
#include <future>
#include <memory>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

namespace {

using namespace winrt;
using namespace winrt::Microsoft::UI::Xaml;
using namespace winrt::Microsoft::UI::Xaml::Controls;
using namespace winrt::Microsoft::UI::Xaml::Media;
using winrt::Windows::UI::Text::FontWeight;
using winrt::Windows::UI::Text::FontWeights;
using winrt::Microsoft::UI::Dispatching::DispatcherQueueTimer;

using graf::windows::NativeCapture;
using graf::windows::AecSelection;
using graf::windows::native_capture_detail::CustodyMutationScope;
using graf::windows::native_capture_detail::newSessionId;
using graf::windows::native_capture_detail::deviceDisplayName;

using graf::windows::systemThemeIsDark;
using graf::windows::shellHighContrast;
using graf::windows::applyWindowChrome;
using graf::windows::AppLocale;
using graf::windows::AppLocaleMode;
namespace AppStrings = graf::windows::AppStrings;
using graf::windows::StringId;
using namespace graf::windows::app;

[[nodiscard]] std::wstring tr(StringId id) {
    return std::wstring(AppStrings::Text(id));
}

[[nodiscard]] std::string trUtf8(StringId id) {
    return std::string(AppStrings::TextUtf8(id));
}

[[nodiscard]] winrt::hstring trH(StringId id) {
    return winrt::hstring(AppStrings::Text(id));
}

class UnavailableAec3 final : public graf::windows::IAec3Processor {
public:
    bool process(const float*, const float*, float*) noexcept override { return false; }
};

AecSelection selectAec() {
    auto native = graf::windows::GrafAEC3WebRtcAdapter::create();
    if (native != nullptr) {
        return {std::shared_ptr<graf::windows::IAec3Processor>(std::move(native)), true};
    }
    return {std::make_shared<UnavailableAec3>(), false};
}

} // namespace


class GrafApp : public ApplicationT<GrafApp, winrt::Microsoft::UI::Xaml::Markup::IXamlMetadataProvider> {
    struct ReminderIntent { graf::windows::ReminderActionTarget target; graf::windows::NoticeAction action; };
public:
    // This native-only app has no generated App.xaml provider. WinUI control
    // resources still need the SDK's type metadata when loading their XBF.
    winrt::Microsoft::UI::Xaml::Markup::IXamlType GetXamlType(winrt::Windows::UI::Xaml::Interop::TypeName const& type) {
        return xamlMetadata_.GetXamlType(type);
    }
    winrt::Microsoft::UI::Xaml::Markup::IXamlType GetXamlType(hstring const& name) {
        return xamlMetadata_.GetXamlType(name);
    }
    winrt::com_array<winrt::Microsoft::UI::Xaml::Markup::XmlnsDefinition> GetXmlnsDefinitions() {
        return xamlMetadata_.GetXmlnsDefinitions();
    }
    void OnLaunched(LaunchActivatedEventArgs const&) {
        try {
            const auto directory = localAppData();
            if (!directory.empty()) attribution_ = std::make_unique<graf::windows::ProductAttributionHandoffStore>(
                directory / "GRAF" / "product-attribution.v1");
        } catch (...) {} // Attribution storage must not prevent sign-in or capture.
        initializeLocalePreference();
        loadOnboardingFlags();
        detectAppDisplayName();
        applyPendingActivation(false);
        Resources().MergedDictionaries().Append(XamlControlsResources());
        const bool systemIsDark = systemThemeIsDark();
        shellIsDark_ = graf::windows::resolveShellIsDark(announcedAppearance_, systemIsDark);
        shellHighContrast_ = shellHighContrast();
        refreshShellPalette(shellIsDark_);
        if (cabinet_) cabinet_->webView().setPreferredColorScheme(shellIsDark_);
        window_ = Window();
        root_ = Grid();
        root_.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);
        root_.Background(themeBrush(L"ApplicationPageBackgroundThemeBrush"));
        window_.Content(root_);
        // Also applies to the native startup-error surface, without WebView2.
        window_.Activated([this](auto const&, WindowActivatedEventArgs const& args) {
            if (mainWindowSized_ || args.WindowActivationState() == WindowActivationState::Deactivated) return;
            mainWindowSized_ = true;
            initializeMainWindowPlacement();
        });
        bool shellReady = false;
        try {
            buildShell();
            window_.AppWindow().Title(L"GRAF");
            applyWindowIcon(window_);
            capture_ = std::make_unique<NativeCapture>(localCustodyRoot(), selectAec());
            capture_->setAllowSystemAudioOnly(onboardingFlags_.allowSystemAudioOnly);
            capture_->startStorageValidation();
            capture_->startRecordingLifecycle();
            capture_->notificationCard().setDarkTheme(shellIsDark_);
            capture_->notificationCard().protectedFramesProvider = [this] { return notificationProtectedFrames(); };
            capture_->notificationCard().interactionPermitProvider = [this] { return interactionPermit(); };
            reminders_ = std::make_unique<graf::windows::MeetingReminderPresenter>(capture_->notificationCard());
            reminders_->onMeetingPresented = [this] { playOptionalNotificationSound(); };
            const auto alive = alive_;
            reminders_->onPreferencesChanged = [this, alive] {
                if (!alive->load()) return;
                refreshLocalNotificationSettings();
                if (cabinet_) cabinet_->webView().refreshNativeSettings();
                queueRecordingNoticeReconcile();
            };
            reminders_->onOpenRecordingRequested = [this, alive](std::string meetingId) {
                if (!alive->load() || shuttingDown_ || exitRequested_) return;
                cancelPendingSharedActivation();
                openMainWindow();
                initializeWebView();
                if (!cabinet_) return;
                const bool safeId = !meetingId.empty() && meetingId.size() <= 128 &&
                    std::all_of(meetingId.begin(), meetingId.end(), [](unsigned char c) {
                        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                            (c >= '0' && c <= '9') || c == '-' || c == '_';
                    });
                const std::string origin = cabinet_->webView().routePolicy().trustedOrigin();
                const std::string targetUrl = safeId ? origin + "/desktop/meetings/" + meetingId
                    : origin + "/desktop/meetings";
                (void)cabinet_->open(targetUrl);
            };
            capture_->onShortRecordingPresented = [this, alive] {
                if (alive->load()) playOptionalNotificationSound();
            };
            reminders_->onActionRequested = [this](auto target, auto action) {
                if (action == graf::windows::NoticeAction::join || action == graf::windows::NoticeAction::joinAndRecord) {
                    beginNativeCalendarJoin({std::move(target), action}); return;
                }
                if (pendingReminderAction_ || reminderFlightAction_) return;
                pendingReminderAction_ = ReminderIntent{std::move(target), action};
                lastReminderRequest_ = 0; // a click requires a new server read
            };
            root_.KeyDown([this](auto const&, auto const& args) {
                if (args.Key() == winrt::Windows::System::VirtualKey::F6 && focusBackgroundSurface()) args.Handled(true);
            });
            capture_->setSessionExpiryHandler([this](std::int64_t seconds) {
                if (!cabinet_ || shuttingDown_) return;
                // The cookie is rewritten only while it still holds the token the
                // request used; a session that changed meanwhile is never prolonged.
                cabinet_->webView().extendAuthCookieExpiry(capture_->authSessionToken(), seconds);
            });
            (void)ensureRecordingIndicator(false);
            refreshNativeState();
            capture_->notificationCard().onPendingShortUnblocked = [this] { queueRecordingNoticeReconcile(); };
            shellReady = true;
        } catch (const winrt::hresult_error& error) {
            showStartupError(error.message().c_str());
        } catch (...) {
            showStartupError(AppStrings::Text(StringId::AppStartupShellError));
        }
        window_.AppWindow().Closing([this](auto const&, auto const& args) {
            if (shuttingDown_) return;
            using namespace graf::windows;
            const auto state = capture_ ? capture_->indicator().state : SessionState::idle;
            const auto action = shellWindowCloseAction(state,
                tray_ && tray_->available(), recordingIndicatorAvailable(), exitRequested_);
            if (action == ShellCloseAction::close) {
                beginExit();
                if (exitWorkDrained()) return;
                // Cancel is a request, not proof that Windows has stopped the
                // deployment. Keep polling before releasing the app lifetime.
            }
            args.Cancel(true);
            // Hiding must not cancel automaticPolicy_: it also owns tracking
            // and end-of-meeting Stop for the current automatic recording.
            if (action == ShellCloseAction::hide) {
                flushMainWindowPlacement();
                cancelCalendarJoin(); window_.AppWindow().Hide();
                maybeShowFirstHideToTrayHint();
            }
            else refreshTrayAvailability();
        });
        window_.Closed([this](auto const&, auto const&) {
            closeMainWindowPlacement();
            cancelPendingSharedActivation(true);
            cancelLocalAudioExport();
            cancelCalendarJoin();
            cancelAgentConnectorWork(true);
            // Teardown is not drain. A resolver owns only copied config/result,
            // but its std::thread still must be reaped before member destruction.
            if (calendarResolverThread_.joinable()) calendarResolverThread_.join();
            shuttingDown_ = true;
            alive_->store(false);
            if (reminderCancellation_) reminderCancellation_->store(true);
            reminderRequestIdentity_ = {};
            resetSummarySync();
            if (reminders_) reminders_->invalidate();
            automaticPolicy_.cancel();
            (void)closeAutomaticPrompt(automaticPromptGeneration_);
            if (cabinet_) cabinet_->webView().close();
            if (settingsWindow_) settingsWindow_.Close();
            stopOnboardingSoundTest();
            permissionCompanion_.close();
            appUpdate_.close();
            if (updateWindow_) updateWindow_.Close();
            if (stateTimer_) stateTimer_.Stop();
            if (micHotkey_) micHotkey_->deactivate();
            if (floatingPill_) floatingPill_->hide();
            micMute_.endMonitoringAndRestore();
            if (capture_) capture_->shutdown();
            // Closed clears the member synchronously. Keep the window alive
            // until its Close call returns, including during app teardown.
            if (const auto indicator = indicatorWindow_) indicator.Close();
            tray_.reset();
        });
        stateTimer_ = window_.Content().DispatcherQueue().CreateTimer();
        stateTimer_.Interval(winrt::Windows::Foundation::TimeSpan{2500000});
        stateTimer_.Tick([this, shellReady](auto const&, auto const&) {
            // Startup can fail after starting storage work. Keep the ordinary
            // exit drain alive, without refreshing a partially constructed shell.
            if (shellReady || exitRequested_) refreshNativeState();
        });
        stateTimer_.Start();
        if (!shellReady) {
            window_.Activate();
            return;
        }
        window_.Activated([this](auto const&, auto const&) {
            if (capture_) capture_->recover(graf::windows::RecoveryTrigger::activation);
            if (!mainWindowHandle_) {
                mainWindowHandle_ = nativeWindowHandle(window_);
                if (!mainWindowHandle_) mainWindowHandle_ = FindWindowW(nullptr, L"GRAF");
            }
            window_.Content().DispatcherQueue().TryEnqueue([this] { initializeWebView(); });
        });
        window_.Activate();
        if (!mainWindowHandle_) {
            mainWindowHandle_ = nativeWindowHandle(window_);
            if (!mainWindowHandle_) mainWindowHandle_ = FindWindowW(nullptr, L"GRAF");
        }
        applyWindowChrome(nativeWindowHandle(window_), shellIsDark_);
        try {
            tray_ = std::make_unique<graf::windows::WindowsTray>(
            reinterpret_cast<std::uintptr_t>(mainWindowHandle_),
            [this] { openMainWindow(); },
            [this] { stopCapture(); },
            [this] { confirmQuitDuringRecording(); },
            [this] { pauseResumeCapture(); },
            [this] { recordCapture(); },
            [this] { openAccountSettings(); },
            [this] {
                if (!shuttingDown_ && capture_ && capture_->notificationCard().visible())
                    capture_->notificationCard().focus();
            },
            [this] { invalidateNotificationInteraction(); });
            tray_->setTheme(shellIsDark_);
            tray_->setUpdateHandler([this] { openUpdateWindow(); });
            const auto alive = alive_;
            tray_->setCalendarHandler([this, alive](graf::windows::UpcomingMeetingRow row) {
                if (alive->load()) beginMenuCalendarJoin(std::move(row));
            });
        } catch (...) {
            trayFailureText_.Text(trH(StringId::AppTrayUnavailableInitial));
            trayFailureText_.Visibility(Visibility::Visible);
            if (trayExitButton_) {
                trayExitButton_.Visibility(Visibility::Visible);
                trayExitButton_.IsEnabled(!exitRequested_);
            }
            problemBannerDismissed_ = false;
            updateProblemBannerVisibility();
            window_.Activate();
        }
        try {
            (void)micMute_.recoverIfNeeded();
            micMute_.onExternalMuteRequested = [this](graf::windows::MicrophoneMuteOrigin origin) {
                if (!capture_ || shuttingDown_ || exitRequested_) return;
                if (capture_->privacyPending()) {
                    pendingExternalMicEvent_ = PendingExternalMicEvent{true, origin};
                    return;
                }
                if (capture_->indicator().state == graf::windows::SessionState::recording) {
                    pauseResumeCaptureWithOrigin(origin);
                }
            };
            micMute_.onExternalUnmuteRequested = [this](graf::windows::MicrophoneMuteOrigin origin) {
                if (!capture_ || shuttingDown_ || exitRequested_) return;
                if (capture_->privacyPending()) {
                    pendingExternalMicEvent_ = PendingExternalMicEvent{false, origin};
                    return;
                }
                if (capture_->indicator().state == graf::windows::SessionState::paused) {
                    pauseResumeCaptureWithOrigin(origin);
                }
            };
            micMute_.onExternalUnmuteConflict = [this] {
                if (!capture_ || shuttingDown_ || exitRequested_) return;
                emitPillNotice(
                    tr(StringId::PillNoticeExternalUnmuteTitle),
                    tr(StringId::PillNoticeExternalUnmuteBody),
                    graf::windows::FloatingPillNoticeTone::warning);
            };
            micMute_.onDefaultInputChangedWhileMuted = [this](const std::string&) {
                if (!capture_ || shuttingDown_ || exitRequested_) return;
                emitPillNotice(
                    tr(StringId::PillNoticeMicSwitchedTitle),
                    tr(StringId::PillNoticeMicSwitchedBody),
                    graf::windows::FloatingPillNoticeTone::warning);
            };
            floatingPill_ = std::make_unique<graf::windows::FloatingRecordingPill>();
            floatingPill_->setDarkTheme(shellIsDark_);
            floatingPill_->onToggleMicrophone = [this] {
                pauseResumeCaptureWithOrigin(graf::windows::MicrophoneMuteOrigin::userControl);
            };
            floatingPill_->onStopRecording = [this] { stopCapture(); };
            floatingPill_->onOpenMainWindow = [this] { openMainWindow(); };
            micHotkey_ = std::make_unique<graf::windows::NativeGlobalMicrophoneHotkey>();
            micHotkey_->onToggle = [this] {
                if (!capture_ || shuttingDown_ || exitRequested_ || capture_->privacyPending()) return;
                const auto state = capture_->indicator().state;
                if (state == graf::windows::SessionState::recording || state == graf::windows::SessionState::paused) {
                    pauseResumeCaptureWithOrigin(graf::windows::MicrophoneMuteOrigin::userControl);
                }
            };
        } catch (...) {}
        refreshNativeState();
        queryStartupTaskState();
        // Permission recovery stays inline; open the wizard on first sign-in or on request.
    }

private:
    void initializeLocalePreference() noexcept {
        try {
            AppStrings::Initialize(localeStore_);
        } catch (...) {}
    }

    void applyCabinetLanguage(const graf::windows::WebView2Host::LanguageAnnouncement& announcement) {
        const auto mode = AppStrings::ParseLocaleMode(announcement.mode).value_or(AppLocaleMode::Auto);
        AppLocale target = AppStrings::GetLocale();
        if (mode == AppLocaleMode::Auto) {
            target = AppStrings::DetectSystemLocale();
        } else if (const auto parsed = AppStrings::ParseExplicitLocale(announcement.locale)) {
            target = *parsed;
        } else {
            return;
        }
        const bool localeChanged = target != AppStrings::GetLocale();
        const bool modeChanged = mode != AppStrings::GetLocaleMode();
        AppStrings::SetLocaleMode(mode);
        AppStrings::SetLocale(target);
        if (localeChanged || modeChanged || !localeStore_.hasSavedPreference()) {
            localeStore_.set({target, mode});
        }
        if (!localeChanged) return;
        refreshLocalizedShellCopy();
    }

    void applyRuntimeStateCopy(graf::windows::WebRuntimeState state) {
        if (!runtimeText_ || !cabinet_) return;
        const auto setFallbackChrome = [this](bool loadingOnly) {
            if (fallbackLoadingRing_) {
                fallbackLoadingRing_.IsActive(loadingOnly);
                fallbackLoadingRing_.Visibility(loadingOnly ? Visibility::Visible : Visibility::Collapsed);
            }
            if (fallbackActionsRow_) {
                fallbackActionsRow_.Visibility(loadingOnly ? Visibility::Collapsed : Visibility::Visible);
            }
            if (fallbackSubtitle_) {
                fallbackSubtitle_.Visibility(loadingOnly ? Visibility::Collapsed : Visibility::Visible);
            }
            if (fallbackHeading_) {
                fallbackHeading_.Visibility(loadingOnly ? Visibility::Collapsed : Visibility::Visible);
            }
        };
        if (state == graf::windows::WebRuntimeState::unavailable) {
            setFallbackChrome(false);
            const auto detail = cabinet_->webView().failureDetail();
            const auto guidance = graf::windows::WindowsOnboardingState::classifyWebViewFailure(detail);
            showCabinetFallback(
                winrt::to_hstring(guidance.title).c_str(),
                winrt::to_hstring(guidance.detail).c_str());
            if (fallbackWebViewDownloadButton_) {
                fallbackWebViewDownloadButton_.Visibility(
                    guidance.isMissingWebViewRuntime ? Visibility::Visible : Visibility::Collapsed);
            }
            runtimeText_.Text(trH(StringId::RuntimeUnavailable));
            runtimeText_.Visibility(Visibility::Visible);
        } else if (state == graf::windows::WebRuntimeState::initializing) {
            setFallbackChrome(true);
            if (fallbackWebViewDownloadButton_) fallbackWebViewDownloadButton_.Visibility(Visibility::Collapsed);
            showCabinetFallback(tr(StringId::RuntimeLoading), tr(StringId::FallbackLoadingCabinetDetail));
            fallbackCabinetAction_.IsEnabled(false);
            runtimeText_.Text(trH(StringId::RuntimeLoading));
            runtimeText_.Visibility(Visibility::Visible);
        } else if (state == graf::windows::WebRuntimeState::authRequired) {
            setFallbackChrome(false);
            if (fallbackWebViewDownloadButton_) fallbackWebViewDownloadButton_.Visibility(Visibility::Collapsed);
            const auto recovery = cabinet_->webView().pendingAuthRecovery();
            if (recovery != graf::windows::WebResponseDecision::ignore) {
                const bool reselect = recovery == graf::windows::WebResponseDecision::workspaceReselection;
                const auto title = tr(reselect ? StringId::AuthReselectTitle : StringId::AuthSignInTitle);
                const auto action = tr(reselect ? StringId::AuthReselectAction : StringId::AuthSignInAction);
                showCabinetFallback(title, tr(reselect ? StringId::AuthReselectDetail : StringId::AuthSignInDetail));
                fallbackCabinetAction_.Content(winrt::box_value(winrt::hstring(action)));
                // The covered document must not retain keyboard focus/input.
                webView_.Visibility(Visibility::Collapsed);
                setAccessible(fallbackCabinetAction_, action, tr(StringId::AuthActionHelp));
                runtimeText_.Text(winrt::hstring(title));
            } else {
                hideCabinetFallback();
                runtimeText_.Text(trH(StringId::RuntimeSigningIn));
            }
            runtimeText_.Visibility(Visibility::Visible);
        } else if (state == graf::windows::WebRuntimeState::unprivileged) {
            setFallbackChrome(false);
            if (fallbackWebViewDownloadButton_) fallbackWebViewDownloadButton_.Visibility(Visibility::Collapsed);
            hideCabinetFallback();
            runtimeText_.Text(trH(StringId::RuntimeUnprivileged));
            runtimeText_.Visibility(Visibility::Visible);
        } else if (state == graf::windows::WebRuntimeState::ready) {
            setFallbackChrome(false);
            if (fallbackWebViewDownloadButton_) fallbackWebViewDownloadButton_.Visibility(Visibility::Collapsed);
            hideCabinetFallback();
            runtimeText_.Text(trH(StringId::RuntimeReady));
            runtimeText_.Visibility(Visibility::Collapsed);
        }
    }

    void refreshLocalizedShellCopy() {
        if (shuttingDown_) return;
        if (backButton_) {
            setAccessible(backButton_, tr(StringId::TitleBarBack));
            ToolTipService::SetToolTip(backButton_, box_value(trH(StringId::TitleBarBackTooltip)));
        }
        if (forwardButton_) {
            setAccessible(forwardButton_, tr(StringId::TitleBarForward));
            ToolTipService::SetToolTip(forwardButton_, box_value(trH(StringId::TitleBarForwardTooltip)));
        }
        if (reloadButton_) {
            setAccessible(reloadButton_, tr(StringId::TitleBarReload));
            ToolTipService::SetToolTip(reloadButton_, box_value(trH(StringId::TitleBarReloadTooltip)));
        }
        if (meetingsButton_) {
            setAccessible(meetingsButton_, tr(StringId::TitleBarHomeA11y));
            ToolTipService::SetToolTip(meetingsButton_, box_value(trH(StringId::TitleBarHomeTooltip)));
        }
        if (zoomOutButton_) {
            setAccessible(zoomOutButton_, tr(StringId::TitleBarZoomOut));
            ToolTipService::SetToolTip(zoomOutButton_, box_value(trH(StringId::TitleBarZoomOutTooltip)));
        }
        if (zoomResetButton_) {
            setAccessible(zoomResetButton_, tr(StringId::TitleBarZoomReset), L"Ctrl+0");
            ToolTipService::SetToolTip(zoomResetButton_, box_value(trH(StringId::TitleBarZoomResetTooltip)));
        }
        if (zoomInButton_) {
            setAccessible(zoomInButton_, tr(StringId::TitleBarZoomIn));
            ToolTipService::SetToolTip(zoomInButton_, box_value(trH(StringId::TitleBarZoomInTooltip)));
        }
        if (problemAttentionButton_) {
            setAccessible(problemAttentionButton_, tr(StringId::TitleBarAttentionA11y));
            ToolTipService::SetToolTip(problemAttentionButton_, box_value(trH(StringId::TitleBarShowWarningTooltip)));
        }
        if (problemBannerDismissButton_) {
            setAccessible(problemBannerDismissButton_, tr(StringId::TitleBarHideWarningA11y));
            ToolTipService::SetToolTip(problemBannerDismissButton_, box_value(trH(StringId::TitleBarHideWarningA11y)));
        }
        if (recordingOptionsButton_) {
            setAccessible(recordingOptionsButton_, tr(StringId::TitleBarRecordingOptionsA11y));
            ToolTipService::SetToolTip(recordingOptionsButton_, box_value(trH(StringId::TitleBarRecordingOptionsTooltip)));
        }
        if (recordingCapsuleStatusButton_) {
            setAccessible(recordingCapsuleStatusButton_, tr(StringId::TitleBarCapsuleDetailsA11y), tr(StringId::TitleBarCapsuleDetailsHelp));
        }
        if (fallbackHeading_) fallbackHeading_.Text(trH(StringId::CommonRecordings));
        if (fallbackSubtitle_) fallbackSubtitle_.Text(trH(StringId::FallbackSubtitle));
        if (fallbackWebViewDownloadButton_) {
            fallbackWebViewDownloadButton_.Content(box_value(trH(StringId::FallbackInstallWebView2)));
            setAccessible(fallbackWebViewDownloadButton_, tr(StringId::FallbackInstallWebView2A11y));
        }
        if (fallbackLocalSettingsButton_) {
            fallbackLocalSettingsButton_.Content(box_value(trH(StringId::FallbackLocalSettings)));
            setAccessible(fallbackLocalSettingsButton_, tr(StringId::FallbackLocalSettings));
        }
        if (flyoutHeaderText_) flyoutHeaderText_.Text(trH(StringId::CommonRecording));
        if (flyoutSettingsButton_) {
            setAccessible(flyoutSettingsButton_, tr(StringId::CommonSettings));
            ToolTipService::SetToolTip(flyoutSettingsButton_, box_value(trH(StringId::CommonSettings)));
        }
        if (recordButton_) {
            lastRecordNeedsPermissionInitialized_ = false;
            if (recordButtonLabel_) recordButtonLabel_.Text(trH(StringId::TitleBarRecordButton));
            setAccessible(recordButton_, tr(StringId::InspectorStartSystemAudioA11y));
            ToolTipService::SetToolTip(recordButton_, box_value(trH(StringId::TitleBarRecordTooltip)));
        }
        if (stopButton_) {
            stopButton_.Content(box_value(trH(StringId::CommonStop)));
            setAccessible(stopButton_, tr(StringId::CommonStopRecording));
            ToolTipService::SetToolTip(stopButton_, box_value(trH(StringId::TitleBarStopTooltip)));
        }
        if (diagnosticsButton_) {
            diagnosticsButton_.Content(box_value(trH(StringId::InspectorCopyDiagnostics)));
            setAccessible(diagnosticsButton_, tr(StringId::InspectorCopyDiagnosticsA11y), tr(StringId::InspectorCopyDiagnosticsHelp));
        }
        if (microphonePicker_) {
            microphonePicker_.Header(box_value(trH(StringId::InspectorMicPickerHeader)));
            setAccessible(microphonePicker_, tr(StringId::InspectorMicPickerA11y), tr(StringId::InspectorMicPickerHelp));
        }
        if (privacyNotice_) privacyNotice_.Text(trH(StringId::InspectorPrivacyNotice));
        if (metersTitle_) metersTitle_.Text(trH(StringId::InspectorLevelsTitle));
        if (microphoneMeterLabel_) microphoneMeterLabel_.Text(trH(StringId::CommonMicrophone));
        if (microphoneMeter_) setAccessible(microphoneMeter_, tr(StringId::InspectorMicLevelA11y));
        if (systemMeterLabel_) systemMeterLabel_.Text(trH(StringId::CommonSystemAudio));
        if (systemRenderMeter_) setAccessible(systemRenderMeter_, tr(StringId::InspectorSystemLevelA11y));
        if (permissionButton_) {
            permissionButton_.Content(box_value(trH(StringId::InspectorAllowMicButton)));
            setAccessible(permissionButton_, tr(StringId::InspectorAllowMicA11y), tr(StringId::InspectorAllowMicHelp));
        }
        if (autoRecordTitle_) autoRecordTitle_.Text(trH(StringId::CommonAutoRecord));
        if (automaticSettingsButton_) automaticSettingsButton_.Content(box_value(trH(StringId::InspectorConfigureAutoRecord)));
        if (custodyHeader_) custodyHeader_.Text(trH(StringId::InspectorLocalCopiesTitle));
        if (flyoutLocalSettingsButton_) {
            flyoutLocalSettingsButton_.Content(box_value(trH(StringId::FallbackLocalSettings)));
            setAccessible(flyoutLocalSettingsButton_, tr(StringId::FallbackLocalSettings));
        }
        if (trayExitButton_) {
            trayExitButton_.Content(box_value(trH(StringId::CommonQuitGraf)));
            setAccessible(trayExitButton_, tr(StringId::InspectorQuitAfterSaveA11y));
        }
        lastPauseVisualInitialized_ = false;
        if (indicatorWindow_) {
            indicatorWindow_.AppWindow().Title(trH(StringId::IndicatorWindowTitle));
            if (indicatorStop_) {
                indicatorStop_.Content(box_value(trH(StringId::CommonStopRecording)));
                setAccessible(indicatorStop_, tr(StringId::IndicatorStopA11y));
            }
        }
        if (updateWindow_) {
            updateWindow_.Title(trH(StringId::UpdateWindowTitle));
            if (updateTitle_) updateTitle_.Text(trH(StringId::UpdateWindowTitle));
            if (updateCheckButton_) {
                updateCheckButton_.Content(box_value(trH(StringId::UpdateCheckAgainButton)));
                setAccessible(updateCheckButton_, tr(StringId::UpdateCheckAgainA11y), tr(StringId::UpdateCheckAgainHelp));
            }
            if (updateInstallButton_) {
                updateInstallButton_.Content(box_value(trH(StringId::UpdateInstallButton)));
                setAccessible(updateInstallButton_, tr(StringId::UpdateInstallA11y), tr(StringId::UpdateInstallHelp));
            }
            if (updateStoreButton_) {
                updateStoreButton_.Content(box_value(trH(StringId::UpdateOpenStoreButton)));
                setAccessible(updateStoreButton_, tr(StringId::UpdateOpenStoreA11y), tr(StringId::UpdateOpenStoreHelp));
            }
            if (updateCancelButton_) {
                updateCancelButton_.Content(box_value(trH(StringId::UpdateCancelButton)));
                setAccessible(updateCancelButton_, tr(StringId::UpdateCancelA11y), tr(StringId::UpdateCancelHelp));
            }
            if (updateCloseButton_) updateCloseButton_.Content(box_value(trH(StringId::CommonClose)));
        }
        if (onboardingLaterBtn_) onboardingLaterBtn_.Content(box_value(trH(StringId::CommonLater)));
        if (onboardingOpenMicSettingsBtn_) onboardingOpenMicSettingsBtn_.Content(box_value(trH(StringId::CompanionOpenSettingsButton)));
        if (onboardingSystemOnlyToggle_) onboardingSystemOnlyToggle_.Content(box_value(trH(StringId::OnboardingSystemOnlyToggle)));
        if (onboardingAutoRecordPicker_) {
            const int selected = onboardingAutoRecordPicker_.SelectedIndex();
            updatingOnboardingControls_ = true;
            onboardingAutoRecordPicker_.Header(box_value(trH(StringId::OnboardingRecordingModeHeader)));
            onboardingAutoRecordPicker_.Items().Clear();
            onboardingAutoRecordPicker_.Items().Append(box_value(trH(StringId::OnboardingModeAskDefault)));
            onboardingAutoRecordPicker_.Items().Append(box_value(trH(StringId::OnboardingModeAuto)));
            onboardingAutoRecordPicker_.Items().Append(box_value(trH(StringId::OnboardingModeManual)));
            onboardingAutoRecordPicker_.SelectedIndex(selected >= 0 ? selected : 0);
            updatingOnboardingControls_ = false;
        }
        if (onboardingAutoStartToggle_) onboardingAutoStartToggle_.Content(box_value(trH(StringId::OnboardingAutoStartToggle)));
        if (onboardingConnectCalendarBtn_) onboardingConnectCalendarBtn_.Content(box_value(trH(StringId::OnboardingConnectCalendarButton)));
        if (onboardingTrialNote_) onboardingTrialNote_.Text(trH(StringId::OnboardingTrialNote));
        if (onboardingBackBtn_) onboardingBackBtn_.Content(box_value(trH(StringId::CommonBack)));
        if (onboardingOpenDemoBtn_) onboardingOpenDemoBtn_.Content(box_value(trH(StringId::OnboardingOpenDemoButton)));
        if (onboardingOverlay_) refreshOnboardingOverlay();
        if (permissionCompanion_.visible()) {
            permissionCompanion_.update({
                appDisplayName_,
                capture_ && capture_->microphonePermissionGranted(),
                shellIsDark_
            });
        }
        if (settingsWindow_) {
            settingsWindow_.AppWindow().Title(trH(StringId::SettingsWindowTitle));
        }
        microphoneChoicesKey_.clear();
        selectedRecordingDisplayKey_.clear();
        if (capture_) capture_->refreshLocalization();
        if (cabinet_) {
            applyRuntimeStateCopy(cabinet_->webView().runtimeState());
            cabinet_->webView().republishLocalRecordings();
            cabinet_->webView().refreshNativeSettings();
        }
        if (tray_) tray_->refreshLocalization();
        refreshTrayAvailability();
        refreshUpdateWindow();
        refreshNativeState();
    }

    void initializeMainWindowPlacement() noexcept {
        using namespace graf::windows;
        // This path runs once per process; tray activation never reloads settings.
        try {
            const auto handle = nativeWindowHandle(window_);
            const auto saved = readMainWindowPlacement();
            if (const auto monitor = mainWindowRestoreMonitor(saved)) {
                // Let Per-Monitor V2/WinUI handle the monitor transition before
                // reading DPI and applying the final physical screen rectangle.
                if (handle && SetWindowPos(handle, nullptr, monitor->work.x, monitor->work.y, 0, 0,
                        SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOZORDER)) {
                    const auto dpi = GetDpiForWindow(handle);
                    if (dpi && dpi <= static_cast<UINT>((std::numeric_limits<std::int32_t>::max)())) {
                        if (const auto rect = restoreMainWindowRect(saved, monitor->work,
                                static_cast<std::int32_t>(dpi), monitor->matchesSaved))
                            window_.AppWindow().MoveAndResize({rect->x, rect->y, rect->width, rect->height});
                    }
                }
            }
        } catch (...) {} // Preference/API failure must not prevent a usable window.
        try {
            const auto alive = alive_;
            placementTimer_ = window_.DispatcherQueue().CreateTimer();
            placementTimer_.IsRepeating(false);
            placementTimer_.Interval(winrt::Windows::Foundation::TimeSpan{2000000});
            placementTick_ = placementTimer_.Tick([this, alive](auto const&, auto const&) {
                if (alive->load()) flushMainWindowPlacement();
            });
            placementAppWindow_ = window_.AppWindow();
            placementChanged_ = placementAppWindow_.Changed([this, alive](auto const& sender, auto const& args) {
                if (!alive->load() || exitRequested_ || shuttingDown_ ||
                    (!args.DidPositionChange() && !args.DidSizeChange())) return;
                try {
                    const auto presenter = sender.Presenter().template try_as<winrt::Microsoft::UI::Windowing::OverlappedPresenter>();
                    if (!sender.IsVisible() || !presenter) return;
                    if (placementEvents_.changed(nativeWindowHandle(window_),
                            presenter.State() == winrt::Microsoft::UI::Windowing::OverlappedPresenterState::Restored)) {
                        placementTimer_.Stop(); placementTimer_.Start();
                    }
                } catch (...) {}
            });
            placementSubscribed_ = true;
            // Drain programmatic startup changes before accepting user geometry.
            window_.DispatcherQueue().TryEnqueue([this, alive] {
                if (alive->load() && !shuttingDown_) placementEvents_.ready();
            });
        } catch (...) { closeMainWindowPlacement(); }
    }
    void flushMainWindowPlacement() noexcept {
        try { if (placementTimer_) placementTimer_.Stop(); } catch (...) {}
        // Use only the normal rectangle already accepted by Changed. Never sample
        // a hidden/maximized/closing frame, including a Quit from the tray.
        placementEvents_.flush();
    }
    void closeMainWindowPlacement() noexcept {
        placementEvents_.stop();
        flushMainWindowPlacement();
        try { if (placementSubscribed_) placementAppWindow_.Changed(placementChanged_); } catch (...) {}
        placementSubscribed_ = false;
        try { if (placementTimer_) placementTimer_.Tick(placementTick_); } catch (...) {}
        placementTimer_ = nullptr; placementAppWindow_ = nullptr;
    }

    void applyPendingActivation(bool showWindow = true) {
        if (shuttingDown_ || exitRequested_ || (capture_ && capture_->updateAdmissionBlocked())) return;
        const CustodyMutationScope mutation(shellMutations_);
        synchronizeAuthGeneration(); // Cancel a confirmed same-cookie owner switch before dispatch.
        const auto activation = takePendingActivation();
        if (activation.authCode && !pendingBrowserAuthVerifier_.empty()) {
            startDesktopAuthExchange(*activation.authCode, {});
        }
        if (activation.handoff) {
            attributionSignInRequested_ = true;
            if (attribution_) {
                try { (void)attribution_->save(*activation.handoff); } catch (...) {}
            }
        }
        if (activation.sharedRoute && cabinet_ &&
            cabinet_->webView().runtimeState() != graf::windows::WebRuntimeState::closed) {
            const auto url = cabinet_->webView().routePolicy().trustedOrigin() + *activation.sharedRoute;
            cancelCalendarJoin(); // A previous resolver cannot replace this reader with its login.
            // open() rejects busy history. Do not hold the activation lock:
            // navigation can synchronously deliver a newer activation.
            const auto accepted = cabinet_->open(url);
            if (accepted.decision == graf::windows::RouteDecision::allow && !shuttingDown_ && !exitRequested_ &&
                cabinet_->webView().runtimeState() != graf::windows::WebRuntimeState::closed &&
                (!capture_ || !capture_->updateAdmissionBlocked())) {
                (void)clearPendingSharedRouteIfRevision(activation.sharedRevision);
                // Persisted attribution still decorates future addressed login,
                // but its older login request must not replace this reader.
                attributionSignInRequested_ = false;
            }
        }
        const bool sharedPending = hasPendingSharedRoute();
        if (!activation.sharedRoute && !sharedPending && attributionSignInRequested_ && cabinet_) {
            attributionSignInRequested_ = false;
            (void)cabinet_->open(cabinet_->webView().signInUrl());
        }
        if (activation.bringForward && showWindow && window_ && !shuttingDown_ && !exitRequested_) {
            window_.AppWindow().Show();
            if (mainWindowHandle_) {
                ShowWindow(mainWindowHandle_, SW_RESTORE);
                SetForegroundWindow(mainWindowHandle_);
            }
            window_.Activate();
        }
    }

    void receiveAuthSession(std::string token, bool currentCookieRead) {
        if (!capture_) return;
        if (currentCookieRead && capture_->authSessionToken() != token) {
            cancelPendingSharedActivation();
            sharedActivationAccount_.reset(); // The next confirmed tuple is a first observation of this session.
        }
        if (currentCookieRead || !token.empty()) capture_->setAuthSessionToken(std::move(token), currentCookieRead);
        else capture_->recover(graf::windows::RecoveryTrigger::activation); // Unknown read is not logout.
        synchronizeAuthGeneration();
    }

    void openMainWindow() {
        if (!window_ || shuttingDown_) return;
        window_.AppWindow().Show();
        if (mainWindowHandle_) {
            ShowWindow(mainWindowHandle_, SW_RESTORE);
            SetForegroundWindow(mainWindowHandle_);
        }
        window_.Activate();
    }

    [[nodiscard]] bool webCabinetReachable() const noexcept {
        return webViewAttached_ && cabinet_ &&
            cabinet_->webView().runtimeState() == graf::windows::WebRuntimeState::ready &&
            (!localFallback_ || localFallback_.Visibility() == Visibility::Collapsed);
    }

    void openAccountSettings() {
        if (shuttingDown_ || exitRequested_) return;
        if (recordingFlyout_) recordingFlyout_.Hide();
        cancelPendingSharedActivation();
        openMainWindow();
        initializeWebView();
        if (!cabinet_) return;
        const auto url = cabinet_->webView().routePolicy().trustedOrigin() + "/desktop/settings/account";
        if (!webCabinetReachable()) {
            const std::wstring notice = tr(StringId::AppCabinetUnavailableSettingsHint);
            localActionNotice_ = notice;
            problemBannerDismissed_ = false;
            if (runtimeText_) {
                runtimeText_.Text(winrt::hstring(notice));
                runtimeText_.Visibility(Visibility::Visible);
            }
            refreshNativeState();
        }
        (void)cabinet_->open(url);
    }

    bool focusBackgroundSurface() {
        // Explicit keyboard navigation is allowed to activate a background
        // surface; automatic detection and capture must never use this path.
        if (shuttingDown_) return false;
        if (capture_ && capture_->notificationCard().visible() &&
            capture_->notificationCard().kind() == graf::windows::NoticeKind::recordingPrompt) {
            capture_->notificationCard().focus();
            return true;
        }
        if (floatingPill_ && floatingPill_->visible()) {
            floatingPill_->focus();
            return true;
        }
        if (capture_ && capture_->indicator().visible && recordingIndicatorAvailable()) {
            indicatorWindow_.Activate();
            if (capture_->indicator().stopAvailable && indicatorStop_.IsEnabled())
                return indicatorStop_.Focus(FocusState::Keyboard);
            return true; // Saving remains reachable without focusing a disabled Stop.
        }
        if (capture_ && capture_->notificationCard().visible()) {
            capture_->notificationCard().focus();
            return true;
        }
        return false;
    }

    std::vector<graf::windows::NoticeRect> notificationProtectedFrames() const {
        std::vector<graf::windows::NoticeRect> frames;
        if (!capture_ || !capture_->indicator().visible) return frames;
        const auto protectWindow = [&frames](HWND handle) {
            RECT rect{};
            if (handle && IsWindowVisible(handle) && !IsIconic(handle) && GetWindowRect(handle, &rect))
                frames.push_back({rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top});
        };
        // Protect the complete compact indicator (floating pill or legacy window), which always contains Stop.
        if (floatingPill_) {
            if (const auto frame = floatingPill_->screenFrame()) frames.push_back(*frame);
        }
        if (indicatorWindow_) protectWindow(nativeWindowHandle(indicatorWindow_));
        if (mainWindowHandle_ && IsWindowVisible(mainWindowHandle_) && !IsIconic(mainWindowHandle_)) {
            try {
                const auto point = recordingCapsule_.TransformToVisual(root_).TransformPoint({0, 0});
                POINT client{};
                const auto scale = static_cast<double>(GetDpiForWindow(mainWindowHandle_)) / 96.0;
                if (!ClientToScreen(mainWindowHandle_, &client) || scale <= 0 ||
                    recordingCapsule_.ActualWidth() <= 0 || recordingCapsule_.ActualHeight() <= 0) {
                    protectWindow(mainWindowHandle_);
                } else frames.push_back({client.x + static_cast<int>(std::floor(point.X * scale)),
                    client.y + static_cast<int>(std::floor(point.Y * scale)),
                    static_cast<int>(std::ceil(recordingCapsule_.ActualWidth() * scale)),
                    static_cast<int>(std::ceil(recordingCapsule_.ActualHeight() * scale))});
            } catch (...) { protectWindow(mainWindowHandle_); }
        }
        return frames;
    }

    void refreshTrayAvailability() {
        if (shuttingDown_ || !window_) return;
        const bool available = tray_ && tray_->available();
        if (trayFailureText_) {
            trayFailureText_.Text(available ? hstring(L"") : trH(StringId::AppTrayUnavailableRefresh));
            trayFailureText_.Visibility(available ? Visibility::Collapsed : Visibility::Visible);
        }
        if (trayExitButton_) {
            trayExitButton_.Visibility(available ? Visibility::Collapsed : Visibility::Visible);
            trayExitButton_.IsEnabled(!exitRequested_);
        }
        if (!available) {
            problemBannerDismissed_ = false;
            updateProblemBannerVisibility();
            // Explorer can disappear after the window has already been hidden.
            // Restore a reachable shell without stealing the meeting's focus.
            if (!window_.AppWindow().IsVisible()) window_.AppWindow().Show(false);
            if (mainWindowHandle_ && IsIconic(mainWindowHandle_))
                ShowWindow(mainWindowHandle_, SW_SHOWNOACTIVATE);
        }
    }

    void buildShell() {
        root_.Background(themeBrush(L"ApplicationPageBackgroundThemeBrush"));
        auto titleBarRow = RowDefinition();
        titleBarRow.Height(GridLengthHelper::Auto());
        root_.RowDefinitions().Append(titleBarRow);
        auto bannerRow = RowDefinition();
        bannerRow.Height(GridLengthHelper::Auto());
        root_.RowDefinitions().Append(bannerRow);
        auto contentRow = RowDefinition();
        contentRow.Height(GridLengthHelper::FromValueAndType(1.0, GridUnitType::Star));
        root_.RowDefinitions().Append(contentRow);
        buildTitleBar();
        buildProblemBanner();
        buildRecordingFlyout();
        content_ = Grid();
        buildMeetingsSurface();
        Grid::SetRow(problemBanner_, 1);
        Grid::SetRow(content_, 2);
        root_.Children().Append(titleBar_);
        root_.Children().Append(problemBanner_);
        root_.Children().Append(content_);
        buildOnboardingOverlay();
        Grid::SetRow(onboardingOverlay_, 1);
        Grid::SetRowSpan(onboardingOverlay_, 2);
        root_.Children().Append(onboardingOverlay_);
        installKeyboardShortcuts();
        window_.Content(root_);
        configureExtendedTitleBar();
    }

    void applyWebViewBackground(bool isDark) noexcept {
        if (!webView_) return;
        try {
            const auto bg = isDark
                ? winrt::Windows::UI::ColorHelper::FromArgb(255, 23, 24, 27)
                : winrt::Windows::UI::ColorHelper::FromArgb(255, 245, 246, 248);
            webView_.DefaultBackgroundColor(bg);
        } catch (...) {
        }
    }

    void applyFlyoutPresenterTheme() noexcept {
        if (!recordingFlyout_) return;
        try {
            if (graf::windows::shellHighContrast()) {
                recordingFlyout_.FlyoutPresenterStyle(nullptr);
                return;
            }
            Style presenterStyle(winrt::xaml_typename<FlyoutPresenter>());
            presenterStyle.Setters().Append(Setter(Control::BackgroundProperty(), themeBrush(L"GrafPanelBrush")));
            presenterStyle.Setters().Append(Setter(Control::BorderBrushProperty(), themeBrush(L"GrafLineSoftBrush")));
            presenterStyle.Setters().Append(Setter(Control::BorderThicknessProperty(), box_value(Thickness{1, 1, 1, 1})));
            presenterStyle.Setters().Append(Setter(Control::CornerRadiusProperty(), box_value(CornerRadius{12, 12, 12, 12})));
            presenterStyle.Setters().Append(Setter(Control::PaddingProperty(), box_value(Thickness{12, 12, 12, 12})));
            recordingFlyout_.FlyoutPresenterStyle(presenterStyle);
        } catch (...) {
        }
    }

    static void styleSplitButtonMode(Button const& button, bool warningMode) {
        if (!button) return;
        if (graf::windows::shellHighContrast()) {
            button.ClearValue(Control::BackgroundProperty());
            button.ClearValue(Control::ForegroundProperty());
            button.ClearValue(Control::BorderBrushProperty());
            return;
        }
        auto resources = button.Resources();
        if (warningMode) {
            const std::pair<const wchar_t*, const wchar_t*> entries[] = {
                {L"AccentButtonBackground", L"GrafWarningButtonBgBrush"},
                {L"AccentButtonBackgroundPointerOver", L"GrafWarningButtonHoverBrush"},
                {L"AccentButtonBackgroundPressed", L"GrafWarningButtonPressedBrush"},
                {L"AccentButtonBackgroundDisabled", L"GrafSurface3Brush"},
                {L"AccentButtonForeground", L"GrafWarningButtonFgBrush"},
                {L"AccentButtonForegroundPointerOver", L"GrafWarningButtonFgBrush"},
                {L"AccentButtonForegroundPressed", L"GrafWarningButtonFgBrush"},
                {L"AccentButtonForegroundDisabled", L"GrafMutedTextBrush"},
                {L"AccentButtonBorderBrush", L"GrafWarningButtonBgBrush"},
                {L"AccentButtonBorderBrushPointerOver", L"GrafWarningButtonHoverBrush"},
                {L"AccentButtonBorderBrushPressed", L"GrafWarningButtonPressedBrush"},
                {L"AccentButtonBorderBrushDisabled", L"GrafLineSoftBrush"},
            };
            for (const auto& [key, token] : entries) resources.Insert(box_value(key), themeBrush(token));
            // WinUI 3 {ThemeResource} bindings inside an already-loaded template do not
            // re-evaluate on Resources().Insert(...) alone; update rest-state properties directly.
            button.Background(themeBrush(L"GrafWarningButtonBgBrush"));
            button.Foreground(themeBrush(L"GrafWarningButtonFgBrush"));
            button.BorderBrush(themeBrush(L"GrafWarningButtonBgBrush"));
        } else {
            const std::pair<const wchar_t*, const wchar_t*> entries[] = {
                {L"AccentButtonBackground", L"GrafAccentSolidBrush"},
                {L"AccentButtonBackgroundPointerOver", L"GrafAccentHoverBrush"},
                {L"AccentButtonBackgroundPressed", L"GrafAccentPressedBrush"},
                {L"AccentButtonBackgroundDisabled", L"GrafSurface3Brush"},
                {L"AccentButtonForeground", L"GrafAccentForegroundBrush"},
                {L"AccentButtonForegroundPointerOver", L"GrafAccentForegroundBrush"},
                {L"AccentButtonForegroundPressed", L"GrafAccentForegroundBrush"},
                {L"AccentButtonForegroundDisabled", L"GrafMutedTextBrush"},
                {L"AccentButtonBorderBrush", L"GrafAccentSolidBrush"},
                {L"AccentButtonBorderBrushPointerOver", L"GrafAccentHoverBrush"},
                {L"AccentButtonBorderBrushPressed", L"GrafAccentPressedBrush"},
                {L"AccentButtonBorderBrushDisabled", L"GrafLineSoftBrush"},
            };
            for (const auto& [key, token] : entries) resources.Insert(box_value(key), themeBrush(token));
            button.Background(themeBrush(L"GrafAccentSolidBrush"));
            button.Foreground(themeBrush(L"GrafAccentForegroundBrush"));
            button.BorderBrush(themeBrush(L"GrafAccentSolidBrush"));
        }
    }

    void buildTitleBar() {
        titleBar_ = Grid();
        titleBar_.Height(42);
        titleBar_.Background(themeBrush(L"GrafPanelBrush"));
        titleBar_.Padding(Thickness{12, 0, 8, 0});
        for (int col = 0; col < 5; ++col) {
            auto definition = ColumnDefinition();
            if (col == 2) definition.Width(GridLengthHelper::FromValueAndType(1.0, GridUnitType::Star));
            else if (col == 4) {
                titleBarRightInset_ = definition;
                titleBarRightInset_.Width(GridLengthHelper::FromValueAndType(138.0, GridUnitType::Pixel));
            } else {
                definition.Width(GridLengthHelper::Auto());
            }
            titleBar_.ColumnDefinitions().Append(definition);
        }

        auto bottomHairline = Border();
        bottomHairline.Height(1);
        bottomHairline.Margin(Thickness{-12, 0, -8, 0});
        bottomHairline.VerticalAlignment(VerticalAlignment::Bottom);
        bottomHairline.HorizontalAlignment(HorizontalAlignment::Stretch);
        bottomHairline.Background(themeBrush(L"GrafLineSoftBrush"));
        bottomHairline.IsHitTestVisible(false);
        Grid::SetColumnSpan(bottomHairline, 5);
        titleBar_.Children().Append(bottomHairline);

        auto brand = TextBlock();
        brand.Text(L"GRAF");
        styleText(brand, 12, FontWeights::SemiBold(), true);
        brand.VerticalAlignment(VerticalAlignment::Center);
        brand.Margin(Thickness{4, 0, 10, 0});
        titleBar_.Children().Append(brand);

        auto controls = StackPanel();
        controls.Orientation(Orientation::Horizontal);
        controls.Spacing(0);
        controls.VerticalAlignment(VerticalAlignment::Center);

        const auto styleQuietTitleBarButton = [](Button const& button) {
            if (graf::windows::shellHighContrast()) return;
            button.CornerRadius(CornerRadius{6, 6, 6, 6});
            button.BorderThickness(Thickness{0, 0, 0, 0});
            auto resources = button.Resources();
            auto transparent = SolidColorBrush(winrt::Microsoft::UI::Colors::Transparent());
            resources.Insert(box_value(L"ButtonBackground"), transparent);
            resources.Insert(box_value(L"ButtonBackgroundPointerOver"), themeBrush(L"GrafSurface2Brush"));
            resources.Insert(box_value(L"ButtonBackgroundPressed"), themeBrush(L"GrafSurface3Brush"));
            resources.Insert(box_value(L"ButtonBackgroundDisabled"), transparent);
            resources.Insert(box_value(L"ButtonForeground"), themeBrush(L"GrafMutedTextBrush"));
            resources.Insert(box_value(L"ButtonForegroundPointerOver"), themeBrush(L"GrafTextBrush"));
            resources.Insert(box_value(L"ButtonForegroundPressed"), themeBrush(L"GrafTextBrush"));
            resources.Insert(box_value(L"ButtonForegroundDisabled"), themeBrush(L"GrafDisabledIconBrush"));
            resources.Insert(box_value(L"ButtonBorderBrush"), transparent);
            resources.Insert(box_value(L"ButtonBorderBrushPointerOver"), transparent);
            resources.Insert(box_value(L"ButtonBorderBrushPressed"), transparent);
            resources.Insert(box_value(L"ButtonBorderBrushDisabled"), transparent);
        };
        const auto compactGlyph = [&styleQuietTitleBarButton](std::wstring glyph, std::wstring label, std::wstring tooltip = {}) {
            auto button = styledButton(L"");
            FontIcon icon;
            icon.Glyph(winrt::hstring(std::move(glyph)));
            icon.FontSize(13);
            button.Content(icon);
            styleQuietTitleBarButton(button);
            button.MinWidth(30);
            button.MinHeight(28);
            button.Width(30);
            button.Height(28);
            button.Padding(Thickness{0, 0, 0, 0});
            setAccessible(button, label);
            if (!tooltip.empty()) {
                ToolTipService::SetToolTip(button, box_value(std::move(tooltip)));
            } else {
                ToolTipService::SetToolTip(button, box_value(std::move(label)));
            }
            return button;
        };
        const auto compactText = [&styleQuietTitleBarButton](std::wstring text, std::wstring accName, std::wstring help = {}) {
            auto button = styledButton(std::move(text));
            styleQuietTitleBarButton(button);
            button.FontSize(12);
            button.MinHeight(28);
            button.Height(28);
            button.Padding(Thickness{8, 0, 8, 0});
            setAccessible(button, std::move(accName), std::move(help));
            return button;
        };
        const auto makeDivider = []() {
            auto sep = Border();
            sep.Width(1);
            sep.Height(14);
            sep.Margin(Thickness{6, 0, 6, 0});
            sep.Background(themeBrush(L"GrafLineSoftBrush"));
            sep.VerticalAlignment(VerticalAlignment::Center);
            return sep;
        };
        const auto makeGroup = []() {
            auto group = StackPanel();
            group.Orientation(Orientation::Horizontal);
            group.Spacing(2);
            group.VerticalAlignment(VerticalAlignment::Center);
            return group;
        };

        auto historyGroup = makeGroup();
        backButton_ = compactGlyph(L"\uE72B", tr(StringId::TitleBarBack), tr(StringId::TitleBarBackTooltip));
        backButton_.Click([this](auto const&, auto const&) {
            cancelPendingSharedActivation();
            if (cabinet_) cabinet_->webView().back();
        });
        forwardButton_ = compactGlyph(L"\uE72A", tr(StringId::TitleBarForward), tr(StringId::TitleBarForwardTooltip));
        forwardButton_.Click([this](auto const&, auto const&) {
            cancelPendingSharedActivation();
            if (cabinet_) cabinet_->webView().forward();
        });
        historyGroup.Children().Append(backButton_);
        historyGroup.Children().Append(forwardButton_);

        auto pageGroup = makeGroup();
        reloadButton_ = compactGlyph(L"\uE72C", tr(StringId::TitleBarReload), tr(StringId::TitleBarReloadTooltip));
        reloadButton_.Click([this](auto const&, auto const&) {
            cancelPendingSharedActivation();
            if (cabinet_) cabinet_->webView().reload();
        });
        meetingsButton_ = compactGlyph(L"\uE80F", tr(StringId::TitleBarHomeA11y), tr(StringId::TitleBarHomeTooltip));
        meetingsButton_.Click([this](auto const&, auto const&) {
            cancelPendingSharedActivation();
            if (cabinet_) (void)cabinet_->openCabinet();
        });
        pageGroup.Children().Append(reloadButton_);
        pageGroup.Children().Append(meetingsButton_);

        auto zoomGroup = makeGroup();
        zoomOutButton_ = compactGlyph(L"\uE738", tr(StringId::TitleBarZoomOut), tr(StringId::TitleBarZoomOutTooltip));
        zoomOutButton_.Click([this](auto const&, auto const&) {
            applyWorkspaceZoom(graf::windows::WorkspaceZoomCommand::decrease);
        });
        zoomResetButton_ = compactText(L"100%", tr(StringId::TitleBarZoomReset), L"Ctrl+0");
        zoomResetButton_.MinWidth(44);
        ToolTipService::SetToolTip(zoomResetButton_, box_value(trH(StringId::TitleBarZoomResetTooltip)));
        zoomResetButton_.Click([this](auto const&, auto const&) {
            applyWorkspaceZoom(graf::windows::WorkspaceZoomCommand::reset);
        });
        zoomInButton_ = compactGlyph(L"\uE710", tr(StringId::TitleBarZoomIn), tr(StringId::TitleBarZoomInTooltip));
        zoomInButton_.Click([this](auto const&, auto const&) {
            applyWorkspaceZoom(graf::windows::WorkspaceZoomCommand::increase);
        });
        zoomGroup.Children().Append(zoomOutButton_);
        zoomGroup.Children().Append(zoomResetButton_);
        zoomGroup.Children().Append(zoomInButton_);

        controls.Children().Append(historyGroup);
        controls.Children().Append(makeDivider());
        controls.Children().Append(pageGroup);
        controls.Children().Append(makeDivider());
        controls.Children().Append(zoomGroup);
        Grid::SetColumn(controls, 1);
        titleBar_.Children().Append(controls);

        titleBarDrag_ = Border();
        titleBarDrag_.Background(SolidColorBrush(winrt::Microsoft::UI::Colors::Transparent()));
        titleBarDrag_.HorizontalAlignment(HorizontalAlignment::Stretch);
        titleBarDrag_.VerticalAlignment(VerticalAlignment::Stretch);
        Grid::SetColumn(titleBarDrag_, 2);
        titleBar_.Children().Append(titleBarDrag_);

        // Единый центр управления записью справа в шапке (без правой панели).
        auto recordingCenter = StackPanel();
        recordingCenter.Orientation(Orientation::Horizontal);
        recordingCenter.Spacing(6);
        recordingCenter.VerticalAlignment(VerticalAlignment::Center);
        recordingCenter.Margin(Thickness{8, 0, 8, 0});

        problemAttentionButton_ = compactGlyph(L"\uE7BA", tr(StringId::TitleBarAttentionA11y), tr(StringId::TitleBarShowWarningTooltip));
        problemAttentionButton_.MinHeight(32);
        problemAttentionButton_.Width(32);
        problemAttentionButton_.Height(32);
        problemAttentionButton_.CornerRadius(CornerRadius{8, 8, 8, 8});
        if (!graf::windows::shellHighContrast()) {
            auto attnRes = problemAttentionButton_.Resources();
            attnRes.Insert(box_value(L"ButtonBackground"), themeBrush(L"GrafWarningTintBrush"));
            attnRes.Insert(box_value(L"ButtonBackgroundPointerOver"), themeBrush(L"GrafSurface2Brush"));
            attnRes.Insert(box_value(L"ButtonBackgroundPressed"), themeBrush(L"GrafSurface3Brush"));
            attnRes.Insert(box_value(L"ButtonForeground"), themeBrush(L"GrafWarningBrush"));
            attnRes.Insert(box_value(L"ButtonForegroundPointerOver"), themeBrush(L"GrafWarningBrush"));
            attnRes.Insert(box_value(L"ButtonForegroundPressed"), themeBrush(L"GrafWarningBrush"));
        }
        problemAttentionButton_.Click([this](auto const&, auto const&) {
            problemBannerDismissed_ = false;
            updateProblemBannerVisibility();
        });
        problemAttentionButton_.Visibility(Visibility::Collapsed);
        recordingCenter.Children().Append(problemAttentionButton_);

        idleRecordingControls_ = StackPanel();
        idleRecordingControls_.Orientation(Orientation::Horizontal);
        idleRecordingControls_.Spacing(0);
        idleRecordingControls_.VerticalAlignment(VerticalAlignment::Center);

        recordButton_ = styledButton(tr(StringId::TitleBarRecordButton), true);
        recordButton_.MinHeight(32);
        recordButton_.Height(32);
        recordButton_.Padding(Thickness{12, 0, 12, 0});
        recordButton_.CornerRadius(CornerRadius{8, 0, 0, 8});
        auto recordContent = StackPanel();
        recordContent.Orientation(Orientation::Horizontal);
        recordContent.Spacing(6);
        recordContent.VerticalAlignment(VerticalAlignment::Center);
        recordButtonIcon_ = FontIcon();
        recordButtonIcon_.Glyph(L"\uEA3B");
        recordButtonIcon_.FontSize(11);
        recordButtonIcon_.VerticalAlignment(VerticalAlignment::Center);
        recordContent.Children().Append(recordButtonIcon_);
        recordButtonLabel_ = TextBlock();
        recordButtonLabel_.Text(trH(StringId::TitleBarRecordButton));
        recordButtonLabel_.FontSize(13);
        recordButtonLabel_.FontWeight(FontWeights::SemiBold());
        recordButtonLabel_.VerticalAlignment(VerticalAlignment::Center);
        recordContent.Children().Append(recordButtonLabel_);
        recordButton_.Content(recordContent);
        ToolTipService::SetToolTip(recordButton_, box_value(trH(StringId::TitleBarRecordTooltip)));
        setAccessible(recordButton_, tr(StringId::InspectorStartSystemAudioA11y));
        recordButton_.Click([this](auto const&, auto const&) { recordCapture(); });
        idleRecordingControls_.Children().Append(recordButton_);

        auto splitDivider = Border();
        splitDivider.Width(1);
        splitDivider.Height(32);
        splitDivider.Background(themeBrush(L"GrafAccentSolidBrush"));
        splitLine_ = Border();
        splitLine_.Width(1);
        splitLine_.Height(18);
        splitLine_.VerticalAlignment(VerticalAlignment::Center);
        splitLine_.Opacity(0.28);
        splitLine_.Background(themeBrush(L"GrafAccentForegroundBrush"));
        splitDivider.Child(splitLine_);
        splitDivider_ = splitDivider;
        idleRecordingControls_.Children().Append(splitDivider_);

        recordingOptionsButton_ = styledButton(L"", true);
        recordingOptionsButton_.MinHeight(32);
        recordingOptionsButton_.Height(32);
        recordingOptionsButton_.Width(28);
        recordingOptionsButton_.Padding(Thickness{0, 0, 0, 0});
        recordingOptionsButton_.CornerRadius(CornerRadius{0, 8, 8, 0});
        auto optionsHost = Grid();
        optionsHost.Width(28);
        optionsHost.Height(32);
        FontIcon optionsChevron;
        optionsChevron.Glyph(L"\uE70D");
        optionsChevron.FontSize(10);
        optionsChevron.HorizontalAlignment(HorizontalAlignment::Center);
        optionsChevron.VerticalAlignment(VerticalAlignment::Center);
        optionsHost.Children().Append(optionsChevron);
        recordingOptionsBadge_ = Border();
        recordingOptionsBadge_.Width(6);
        recordingOptionsBadge_.Height(6);
        recordingOptionsBadge_.CornerRadius(CornerRadius{3, 3, 3, 3});
        recordingOptionsBadge_.Background(themeBrush(L"GrafWarningBrush"));
        recordingOptionsBadge_.HorizontalAlignment(HorizontalAlignment::Right);
        recordingOptionsBadge_.VerticalAlignment(VerticalAlignment::Top);
        recordingOptionsBadge_.Margin(Thickness{0, 5, 4, 0});
        recordingOptionsBadge_.Visibility(Visibility::Collapsed);
        optionsHost.Children().Append(recordingOptionsBadge_);
        recordingOptionsButton_.Content(optionsHost);
        ToolTipService::SetToolTip(recordingOptionsButton_, box_value(trH(StringId::TitleBarRecordingOptionsTooltip)));
        setAccessible(recordingOptionsButton_, tr(StringId::TitleBarRecordingOptionsA11y));
        recordingOptionsButton_.Click([this](auto const&, auto const&) {
            showRecordingFlyout(recordingOptionsButton_);
        });
        idleRecordingControls_.Children().Append(recordingOptionsButton_);
        recordingCenter.Children().Append(idleRecordingControls_);

        recordingCapsule_ = Border();
        recordingCapsule_.Height(32);
        recordingCapsule_.CornerRadius(CornerRadius{8, 8, 8, 8});
        recordingCapsule_.Padding(Thickness{4, 0, 3, 0});
        recordingCapsule_.Background(themeBrush(L"GrafSurfaceBrush"));
        recordingCapsule_.BorderBrush(themeBrush(L"GrafDangerSolidBrush"));
        recordingCapsule_.BorderThickness(Thickness{1, 1, 1, 1});
        recordingCapsule_.Visibility(Visibility::Collapsed);

        auto capsuleRow = StackPanel();
        capsuleRow.Orientation(Orientation::Horizontal);
        capsuleRow.Spacing(4);
        capsuleRow.VerticalAlignment(VerticalAlignment::Center);

        recordingCapsuleStatusButton_ = Button();
        styleQuietTitleBarButton(recordingCapsuleStatusButton_);
        recordingCapsuleStatusButton_.MinHeight(26);
        recordingCapsuleStatusButton_.Height(26);
        recordingCapsuleStatusButton_.Padding(Thickness{6, 0, 6, 0});
        setAccessible(recordingCapsuleStatusButton_, tr(StringId::TitleBarCapsuleDetailsA11y), tr(StringId::TitleBarCapsuleDetailsHelp));
        recordingCapsuleStatusButton_.Click([this](auto const&, auto const&) {
            showRecordingFlyout(recordingCapsuleStatusButton_);
        });
        auto statusContent = StackPanel();
        statusContent.Orientation(Orientation::Horizontal);
        statusContent.Spacing(6);
        statusContent.VerticalAlignment(VerticalAlignment::Center);
        recordingProgressRing_ = ProgressRing();
        recordingProgressRing_.Width(12);
        recordingProgressRing_.Height(12);
        recordingProgressRing_.IsActive(false);
        recordingProgressRing_.Visibility(Visibility::Collapsed);
        statusContent.Children().Append(recordingProgressRing_);
        recordingStatusDot_ = Border();
        recordingStatusDot_.Width(8);
        recordingStatusDot_.Height(8);
        recordingStatusDot_.CornerRadius(CornerRadius{4, 4, 4, 4});
        recordingStatusDot_.Background(themeBrush(L"GrafDangerSolidBrush"));
        recordingStatusDot_.VerticalAlignment(VerticalAlignment::Center);
        statusContent.Children().Append(recordingStatusDot_);
        recordingStripText_ = TextBlock();
        styleText(recordingStripText_, 12, FontWeights::SemiBold());
        recordingStripText_.TextWrapping(TextWrapping::NoWrap);
        recordingStripText_.VerticalAlignment(VerticalAlignment::Center);
        winrt::Microsoft::UI::Xaml::Documents::Typography::SetNumeralAlignment(
            recordingStripText_, winrt::Microsoft::UI::Xaml::FontNumeralAlignment::Tabular);
        setAccessible(recordingStripText_, tr(StringId::IndicatorRecording), tr(StringId::StripIndicatorHelp));
        statusContent.Children().Append(recordingStripText_);
        FontIcon capsuleChevron;
        capsuleChevron.Glyph(L"\uE70D");
        capsuleChevron.FontSize(9);
        capsuleChevron.Foreground(themeBrush(L"GrafMutedTextBrush"));
        capsuleChevron.VerticalAlignment(VerticalAlignment::Center);
        statusContent.Children().Append(capsuleChevron);
        recordingCapsuleStatusButton_.Content(statusContent);
        capsuleRow.Children().Append(recordingCapsuleStatusButton_);

        auto capsuleSep = Border();
        capsuleSep.Width(1);
        capsuleSep.Height(16);
        capsuleSep.Margin(Thickness{2, 0, 2, 0});
        capsuleSep.Background(themeBrush(L"GrafLineSoftBrush"));
        capsuleSep.VerticalAlignment(VerticalAlignment::Center);
        capsuleRow.Children().Append(capsuleSep);

        pauseButton_ = compactGlyph(L"\uE720", tr(StringId::CommonMuteMicrophone), tr(StringId::TitleBarMuteTooltip));
        pauseButton_.MinHeight(26);
        pauseButton_.Width(28);
        pauseButton_.Height(26);
        pauseButton_.CornerRadius(CornerRadius{6, 6, 6, 6});
        pauseButton_.Click([this](auto const&, auto const&) {
            pauseResumeCapture();
        });
        capsuleRow.Children().Append(pauseButton_);

        stopButton_ = dangerButton(tr(StringId::CommonStop));
        stopButton_.FontSize(12);
        stopButton_.FontWeight(FontWeights::SemiBold());
        stopButton_.MinHeight(26);
        stopButton_.Height(26);
        stopButton_.Padding(Thickness{10, 0, 10, 0});
        stopButton_.CornerRadius(CornerRadius{6, 6, 6, 6});
        setAccessible(stopButton_, tr(StringId::CommonStopRecording));
        ToolTipService::SetToolTip(stopButton_, box_value(trH(StringId::TitleBarStopTooltip)));
        stopButton_.Click([this](auto const&, auto const&) { stopCapture(); });
        capsuleRow.Children().Append(stopButton_);

        recordingCapsule_.Child(capsuleRow);
        recordingCenter.Children().Append(recordingCapsule_);
        Grid::SetColumn(recordingCenter, 3);
        titleBar_.Children().Append(recordingCenter);

        updateZoomControls();
    }

    void configureExtendedTitleBar() noexcept {
        try {
            if (!window_ || !titleBarDrag_) return;
            if (winrt::Microsoft::UI::Windowing::AppWindowTitleBar::IsCustomizationSupported()) {
                auto appTitleBar = window_.AppWindow().TitleBar();
                appTitleBar.ExtendsContentIntoTitleBar(true);
                appTitleBar.PreferredHeightOption(winrt::Microsoft::UI::Windowing::TitleBarHeightOption::Tall);
                if (titleBar_) titleBar_.Height(48);
                window_.SetTitleBar(titleBarDrag_);
                graf::windows::applyTitleBarChrome(appTitleBar, shellIsDark_, shellHighContrast());
                updateTitleBarInsets();
            } else if (titleBarRightInset_) {
                titleBarRightInset_.Width(GridLengthHelper::FromValueAndType(0.0, GridUnitType::Pixel));
            }
        } catch (...) {
        }
    }

    void updateTitleBarInsets() noexcept {
        try {
            if (!window_ || !titleBarRightInset_) return;
            if (!winrt::Microsoft::UI::Windowing::AppWindowTitleBar::IsCustomizationSupported()) return;
            const auto insetPx = window_.AppWindow().TitleBar().RightInset();
            if (insetPx <= 0) return;
            const auto handle = nativeWindowHandle(window_);
            const double scale = handle ? static_cast<double>(GetDpiForWindow(handle)) / 96.0 : 1.0;
            const double logicalInset = scale > 0.0 ? static_cast<double>(insetPx) / scale : 138.0;
            titleBarRightInset_.Width(GridLengthHelper::FromValueAndType(logicalInset, GridUnitType::Pixel));
        } catch (...) {
        }
    }

    void installKeyboardShortcuts() {
        using winrt::Microsoft::UI::Xaml::Input::KeyboardAccelerator;
        using winrt::Windows::System::VirtualKey;
        using winrt::Windows::System::VirtualKeyModifiers;
        const auto bindZoom = [this](VirtualKey key, graf::windows::WorkspaceZoomCommand command) {
            KeyboardAccelerator accelerator;
            accelerator.Modifiers(VirtualKeyModifiers::Control);
            accelerator.Key(key);
            accelerator.Invoked([this, command](auto const&, auto const& args) {
                applyWorkspaceZoom(command);
                args.Handled(true);
            });
            root_.KeyboardAccelerators().Append(accelerator);
        };
        bindZoom(VirtualKey::Add, graf::windows::WorkspaceZoomCommand::increase);
        bindZoom(static_cast<VirtualKey>(187), graf::windows::WorkspaceZoomCommand::increase);
        bindZoom(VirtualKey::Subtract, graf::windows::WorkspaceZoomCommand::decrease);
        bindZoom(static_cast<VirtualKey>(189), graf::windows::WorkspaceZoomCommand::decrease);
        bindZoom(VirtualKey::Number0, graf::windows::WorkspaceZoomCommand::reset);
        bindZoom(VirtualKey::NumberPad0, graf::windows::WorkspaceZoomCommand::reset);
        const auto bindCaptureKey = [this](VirtualKey key, std::function<void()> action) {
            KeyboardAccelerator accelerator;
            accelerator.Modifiers(VirtualKeyModifiers::Control | VirtualKeyModifiers::Shift);
            accelerator.Key(key);
            accelerator.Invoked([action = std::move(action)](auto const&, auto const& args) {
                action();
                args.Handled(true);
            });
            root_.KeyboardAccelerators().Append(accelerator);
        };
        bindCaptureKey(VirtualKey::R, [this] {
            if (canStartRecording()) recordCapture();
        });
        bindCaptureKey(VirtualKey::M, [this] {
            if (capture_ && (capture_->indicator().state == graf::windows::SessionState::recording ||
                             capture_->indicator().state == graf::windows::SessionState::paused)) {
                pauseResumeCapture();
            }
        });
        bindCaptureKey(VirtualKey::S, [this] {
            if (capture_ && capture_->indicator().visible && capture_->indicator().stopAvailable) {
                stopCapture();
            }
        });
        const auto bindNavKey = [this](VirtualKeyModifiers mods, VirtualKey key, std::function<void()> action) {
            KeyboardAccelerator accelerator;
            accelerator.Modifiers(mods);
            accelerator.Key(key);
            accelerator.Invoked([action = std::move(action)](auto const&, auto const& args) {
                action();
                args.Handled(true);
            });
            root_.KeyboardAccelerators().Append(accelerator);
        };
        bindNavKey(VirtualKeyModifiers::Menu, VirtualKey::Left, [this] {
            if (cabinet_ && cabinet_->webView().canGoBack()) {
                cancelPendingSharedActivation();
                cabinet_->webView().back();
            }
        });
        bindNavKey(VirtualKeyModifiers::Menu, VirtualKey::Right, [this] {
            if (cabinet_ && cabinet_->webView().canGoForward()) {
                cancelPendingSharedActivation();
                cabinet_->webView().forward();
            }
        });
        bindNavKey(VirtualKeyModifiers::Control, VirtualKey::R, [this] {
            if (cabinet_) {
                cancelPendingSharedActivation();
                cabinet_->webView().reload();
            }
        });
        bindNavKey(VirtualKeyModifiers::Control | VirtualKeyModifiers::Shift, VirtualKey::H, [this] {
            if (cabinet_) {
                cancelPendingSharedActivation();
                (void)cabinet_->openCabinet();
            }
        });
    }

    void updateZoomControls() {
        if (!zoomOutButton_ || !zoomResetButton_ || !zoomInButton_) return;
        const auto pref = zoomStore_.preference();
        const int pct = pref.percentage();
        zoomResetButton_.Content(box_value(winrt::to_hstring(std::to_string(pct) + "%")));
        zoomResetButton_.IsEnabled(pref != graf::windows::WorkspaceZoomPreference());
        zoomOutButton_.IsEnabled(pref.value > graf::windows::WorkspaceZoomPreference::minimumValue + 0.001);
        zoomInButton_.IsEnabled(pref.value < graf::windows::WorkspaceZoomPreference::maximumValue - 0.001);
    }

    void applyWorkspaceZoom(graf::windows::WorkspaceZoomCommand command) {
        zoomStore_.apply(command);
        if (cabinet_) cabinet_->webView().setWorkspaceZoom(zoomStore_.preference());
        updateZoomControls();
    }

    void buildProblemBanner() {
        problemBanner_ = Border();
        problemBanner_.Background(themeBrush(L"GrafSurfaceBrush"));
        problemBanner_.BorderBrush(themeBrush(L"GrafLineSoftBrush"));
        problemBanner_.BorderThickness(Thickness{0, 0, 0, 1});
        problemBanner_.Padding(Thickness{14, 6, 10, 6});
        problemBanner_.Visibility(Visibility::Collapsed);

        auto container = StackPanel();
        container.Spacing(6);

        auto row = Grid();
        auto iconColumn = ColumnDefinition();
        iconColumn.Width(GridLengthHelper::Auto());
        row.ColumnDefinitions().Append(iconColumn);
        auto textColumn = ColumnDefinition();
        textColumn.Width(GridLengthHelper::FromValueAndType(1.0, GridUnitType::Star));
        row.ColumnDefinitions().Append(textColumn);
        for (int col = 0; col < 3; ++col) {
            auto actionColumn = ColumnDefinition();
            actionColumn.Width(GridLengthHelper::Auto());
            row.ColumnDefinitions().Append(actionColumn);
        }

        problemBannerIcon_ = FontIcon();
        problemBannerIcon_.Glyph(L"\uE7BA");
        problemBannerIcon_.FontSize(14);
        problemBannerIcon_.Foreground(themeBrush(L"GrafWarningBrush"));
        problemBannerIcon_.VerticalAlignment(VerticalAlignment::Center);
        problemBannerIcon_.Margin(Thickness{0, 0, 10, 0});
        Grid::SetColumn(problemBannerIcon_, 0);
        row.Children().Append(problemBannerIcon_);

        auto messages = StackPanel();
        messages.Spacing(2);
        messages.VerticalAlignment(VerticalAlignment::Center);
        readinessText_ = TextBlock();
        styleText(readinessText_, 12);
        messages.Children().Append(readinessText_);
        captureOutcomeText_ = TextBlock();
        styleText(captureOutcomeText_, 12);
        captureOutcomeText_.Visibility(Visibility::Collapsed);
        messages.Children().Append(captureOutcomeText_);
        trayFailureText_ = TextBlock();
        styleText(trayFailureText_, 12);
        trayFailureText_.Visibility(Visibility::Collapsed);
        messages.Children().Append(trayFailureText_);
        Grid::SetColumn(messages, 1);
        row.Children().Append(messages);

        permissionButton_ = styledButton(tr(StringId::InspectorAllowMicButton));
        permissionButton_.MinHeight(28);
        permissionButton_.Margin(Thickness{8, 0, 0, 0});
        setAccessible(permissionButton_, tr(StringId::InspectorAllowMicA11y),
                      tr(StringId::InspectorAllowMicHelp));
        permissionButton_.Click([this](auto const&, auto const&) {
            showPermissionOnboarding();
        });
        permissionButton_.Visibility(Visibility::Collapsed);
        Grid::SetColumn(permissionButton_, 2);
        row.Children().Append(permissionButton_);

        trayExitButton_ = styledButton(tr(StringId::CommonQuitGraf));
        trayExitButton_.MinHeight(28);
        trayExitButton_.Margin(Thickness{8, 0, 0, 0});
        trayExitButton_.Visibility(Visibility::Collapsed);
        trayExitButton_.Click([this](auto const&, auto const&) { confirmQuitDuringRecording(); });
        setAccessible(trayExitButton_, tr(StringId::InspectorQuitAfterSaveA11y));
        Grid::SetColumn(trayExitButton_, 3);
        row.Children().Append(trayExitButton_);

        problemBannerDismissButton_ = iconButton(Symbol::Cancel, tr(StringId::TitleBarHideWarningA11y));
        problemBannerDismissButton_.MinHeight(28);
        problemBannerDismissButton_.Width(28);
        problemBannerDismissButton_.Height(28);
        problemBannerDismissButton_.Margin(Thickness{8, 0, 0, 0});
        problemBannerDismissButton_.Visibility(Visibility::Collapsed);
        problemBannerDismissButton_.Click([this](auto const&, auto const&) { dismissProblemBanner(); });
        Grid::SetColumn(problemBannerDismissButton_, 4);
        row.Children().Append(problemBannerDismissButton_);

        container.Children().Append(row);

        selectedRecordingPanel_ = ContentControl();
        selectedRecordingPanel_.IsTabStop(true);
        selectedRecordingPanel_.HorizontalContentAlignment(HorizontalAlignment::Stretch);
        selectedRecordingPanel_.Visibility(Visibility::Collapsed);
        container.Children().Append(selectedRecordingPanel_);

        problemBanner_.Child(container);
    }

    void buildRecordingFlyout() {
        recordingFlyout_ = Flyout();
        recordingFlyout_.Placement(winrt::Microsoft::UI::Xaml::Controls::Primitives::FlyoutPlacementMode::BottomEdgeAlignedRight);
        applyFlyoutPresenterTheme();
        recordingFlyout_.Opened([this](auto const&, auto const&) {
            if (!capture_ || !meters_) return;
            const auto& snap = capture_->indicator();
            if (!snap.visible) return;
            const bool paused = snap.state == graf::windows::SessionState::paused;
            const bool micLost = snap.state == graf::windows::SessionState::degraded &&
                snap.reason == graf::windows::ReasonCode::microphoneEndpointUnavailable;
            const auto levels = capture_->audioLevels();
            updateMeter(microphoneMeter_, microphoneMeterFill_, paused || micLost ? 0.0F : levels.microphone);
            updateMeter(systemRenderMeter_, systemRenderMeterFill_, levels.systemRender);
        });
        auto scroll = ScrollViewer();
        scroll.VerticalScrollBarVisibility(ScrollBarVisibility::Auto);
        scroll.HorizontalScrollBarVisibility(ScrollBarVisibility::Disabled);
        scroll.MaxHeight(460);

        auto body = StackPanel();
        body.Width(316);
        body.Padding(Thickness{4, 4, 4, 4});
        body.Spacing(12);
        body.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);
        recordingFlyoutContent_ = body;

        auto header = Grid();
        header.ColumnDefinitions().Append(ColumnDefinition());
        auto headerActionColumn = ColumnDefinition();
        headerActionColumn.Width(GridLengthHelper::FromValueAndType(32.0, GridUnitType::Pixel));
        header.ColumnDefinitions().Append(headerActionColumn);
        flyoutHeaderText_ = TextBlock();
        flyoutHeaderText_.Text(trH(StringId::CommonRecording));
        styleText(flyoutHeaderText_, 15, FontWeights::SemiBold());
        flyoutHeaderText_.VerticalAlignment(VerticalAlignment::Center);
        header.Children().Append(flyoutHeaderText_);
        flyoutSettingsButton_ = iconButton(Symbol::Setting, tr(StringId::CommonSettings));
        flyoutSettingsButton_.MinHeight(32);
        flyoutSettingsButton_.Width(32);
        flyoutSettingsButton_.Height(32);
        flyoutSettingsButton_.Padding(Thickness{0, 0, 0, 0});
        flyoutSettingsButton_.Click([this](auto const&, auto const&) { openAccountSettings(); });
        setAccessible(flyoutSettingsButton_, tr(StringId::CommonSettings));
        ToolTipService::SetToolTip(flyoutSettingsButton_, box_value(trH(StringId::CommonSettings)));
        Grid::SetColumn(flyoutSettingsButton_, 1);
        header.Children().Append(flyoutSettingsButton_);
        body.Children().Append(header);

        captureStatus_ = TextBlock();
        styleText(captureStatus_, 13, FontWeights::SemiBold());
        setAccessible(captureStatus_, tr(StringId::InspectorCaptureStatusA11y), tr(StringId::InspectorCaptureStatusHelp));
        body.Children().Append(captureStatus_);

        auto meters = StackPanel();
        meters.Spacing(6);
        metersTitle_ = TextBlock();
        metersTitle_.Text(trH(StringId::InspectorLevelsTitle));
        styleText(metersTitle_, 12, FontWeights::SemiBold());
        meters.Children().Append(metersTitle_);
        microphoneMeterLabel_ = TextBlock();
        microphoneMeterLabel_.Text(trH(StringId::CommonMicrophone));
        styleText(microphoneMeterLabel_, 11, FontWeights::Normal(), true);
        meters.Children().Append(microphoneMeterLabel_);
        microphoneMeter_ = Grid();
        microphoneMeter_.Height(6);
        microphoneMeter_.CornerRadius(CornerRadius{3, 3, 3, 3});
        microphoneMeter_.Background(themeBrush(L"ControlFillColorSecondaryBrush"));
        microphoneMeterFill_ = Border();
        microphoneMeterFill_.HorizontalAlignment(HorizontalAlignment::Left);
        microphoneMeterFill_.Height(6);
        microphoneMeterFill_.CornerRadius(CornerRadius{3, 3, 3, 3});
        microphoneMeterFill_.Width(0);
        microphoneMeterFill_.Background(themeBrush(L"AccentFillColorDefaultBrush"));
        microphoneMeter_.Children().Append(microphoneMeterFill_);
        setAccessible(microphoneMeter_, tr(StringId::InspectorMicLevelA11y));
        meters.Children().Append(microphoneMeter_);
        systemMeterLabel_ = TextBlock();
        systemMeterLabel_.Text(trH(StringId::CommonSystemAudio));
        styleText(systemMeterLabel_, 11, FontWeights::Normal(), true);
        meters.Children().Append(systemMeterLabel_);
        systemRenderMeter_ = Grid();
        systemRenderMeter_.Height(6);
        systemRenderMeter_.CornerRadius(CornerRadius{3, 3, 3, 3});
        systemRenderMeter_.Background(themeBrush(L"ControlFillColorSecondaryBrush"));
        systemRenderMeterFill_ = Border();
        systemRenderMeterFill_.HorizontalAlignment(HorizontalAlignment::Left);
        systemRenderMeterFill_.Height(6);
        systemRenderMeterFill_.CornerRadius(CornerRadius{3, 3, 3, 3});
        systemRenderMeterFill_.Width(0);
        systemRenderMeterFill_.Background(themeBrush(L"AccentFillColorDefaultBrush"));
        systemRenderMeter_.Children().Append(systemRenderMeterFill_);
        setAccessible(systemRenderMeter_, tr(StringId::InspectorSystemLevelA11y));
        meters.Children().Append(systemRenderMeter_);
        meters.Visibility(Visibility::Collapsed);
        meters_ = meters;
        body.Children().Append(meters_);

        privacyNotice_ = TextBlock();
        privacyNotice_.Text(trH(StringId::InspectorPrivacyNotice));
        styleText(privacyNotice_, 11, FontWeights::Normal(), true);
        privacyNotice_.Visibility(Visibility::Collapsed);
        body.Children().Append(privacyNotice_);

        microphonePicker_ = ComboBox();
        microphonePicker_.Header(box_value(trH(StringId::InspectorMicPickerHeader)));
        microphonePicker_.HorizontalAlignment(HorizontalAlignment::Stretch);
        setAccessible(microphonePicker_, tr(StringId::InspectorMicPickerA11y), tr(StringId::InspectorMicPickerHelp));
        microphonePicker_.SelectionChanged([this](auto const&, auto const&) {
            if (updatingMicrophonePicker_ || !capture_) return;
            const auto item = microphonePicker_.SelectedItem().try_as<ComboBoxItem>();
            if (!item) return;
            const auto identity = winrt::to_string(unbox_value<hstring>(item.Tag()));
            microphoneSettingError_ = capture_->selectMicrophone(identity) ? L"" : tr(StringId::InspectorMicSaveFailed);
            // The state timer refreshes the picker after SelectionChanged returns.
            // Clearing its items inside this callback invalidates WinUI selection.
            microphoneChoicesKey_.clear();
            if (cabinet_) cabinet_->webView().refreshNativeSettings();
        });
        body.Children().Append(microphonePicker_);
        microphoneSourceText_ = TextBlock();
        styleText(microphoneSourceText_, 11, FontWeights::Normal(), true);
        body.Children().Append(microphoneSourceText_);

        auto autoRecordCard = StackPanel();
        autoRecordCard.Spacing(6);
        autoRecordTitle_ = TextBlock();
        autoRecordTitle_.Text(trH(StringId::CommonAutoRecord));
        styleText(autoRecordTitle_, 12, FontWeights::SemiBold());
        autoRecordCard.Children().Append(autoRecordTitle_);
        autoRecordDetail_ = TextBlock();
        autoRecordDetail_.Text(trH(StringId::InspectorAutoRecordCheckingUnavailable));
        styleText(autoRecordDetail_, 12, FontWeights::Normal(), true);
        autoRecordCard.Children().Append(autoRecordDetail_);
        automaticSettingsButton_ = styledButton(tr(StringId::InspectorConfigureAutoRecord));
        automaticSettingsButton_.MinHeight(32);
        automaticSettingsButton_.Click([this](auto const&, auto const&) {
            if (recordingFlyout_) recordingFlyout_.Hide();
            cancelPendingSharedActivation();
            if (webCabinetReachable() && cabinet_ &&
                cabinet_->open(cabinet_->webView().routePolicy().trustedOrigin() + "/desktop/settings/recording").decision == graf::windows::RouteDecision::allow) {
                openMainWindow();
                return;
            }
            openNativeSettings();
        });
        autoRecordCard.Children().Append(automaticSettingsButton_);
        body.Children().Append(card(autoRecordCard, 10));

        auto custody = StackPanel();
        custody.Spacing(6);
        custodyHeader_ = TextBlock();
        custodyHeader_.Text(trH(StringId::InspectorLocalCopiesTitle));
        styleText(custodyHeader_, 12, FontWeights::SemiBold());
        custody.Children().Append(custodyHeader_);
        custodyStatus_ = TextBlock();
        custodyStatus_.Text(trH(StringId::InspectorLocalQueueLoading));
        styleText(custodyStatus_, 12, FontWeights::Normal(), true);
        custody.Children().Append(custodyStatus_);
        flyoutLocalSettingsButton_ = styledButton(tr(StringId::FallbackLocalSettings));
        flyoutLocalSettingsButton_.MinHeight(32);
        flyoutLocalSettingsButton_.Click([this](auto const&, auto const&) {
            if (recordingFlyout_) recordingFlyout_.Hide();
            cancelPendingSharedActivation();
            if (webCabinetReachable() && cabinet_ &&
                cabinet_->open(cabinet_->webView().routePolicy().trustedOrigin() + "/desktop/settings/recording").decision == graf::windows::RouteDecision::allow) {
                openMainWindow();
                return;
            }
            openNativeSettings();
        });
        setAccessible(flyoutLocalSettingsButton_, tr(StringId::FallbackLocalSettings));
        custody.Children().Append(flyoutLocalSettingsButton_);
        body.Children().Append(card(custody, 10));

        diagnosticsButton_ = styledButton(tr(StringId::InspectorCopyDiagnostics));
        diagnosticsButton_.MinHeight(32);
        setAccessible(diagnosticsButton_, tr(StringId::InspectorCopyDiagnosticsA11y),
            tr(StringId::InspectorCopyDiagnosticsHelp));
        diagnosticsButton_.Visibility(Visibility::Collapsed);
        diagnosticsButton_.Click([this](auto const&, auto const&) {
            if (!capture_ || capture_->diagnostics().empty()) return;
            try {
                winrt::Windows::ApplicationModel::DataTransfer::DataPackage package;
                package.SetText(winrt::to_hstring(capture_->diagnostics()));
                winrt::Windows::ApplicationModel::DataTransfer::Clipboard::SetContent(package);
                winrt::Windows::ApplicationModel::DataTransfer::Clipboard::Flush();
                localActionNotice_ = tr(StringId::InspectorDiagnosticsCopied);
            } catch (...) { localActionNotice_ = tr(StringId::InspectorDiagnosticsCopyFailed); }
            refreshNativeState();
        });
        body.Children().Append(diagnosticsButton_);

        runtimeText_ = TextBlock();
        runtimeText_.Text(trH(StringId::RuntimeConnecting));
        styleText(runtimeText_, 11, FontWeights::Normal(), true);
        body.Children().Append(runtimeText_);

        scroll.Content(body);
        recordingFlyout_.Content(scroll);
    }

    void buildMeetingsSurface() {
        meetingsSurface_ = Grid();
        meetingsSurface_.Background(themeBrush(L"ApplicationPageBackgroundThemeBrush"));
        webView_ = WebView2();
        webView_.HorizontalAlignment(HorizontalAlignment::Stretch);
        webView_.VerticalAlignment(VerticalAlignment::Stretch);
        applyWebViewBackground(shellIsDark_);
        meetingsSurface_.Children().Append(webView_);
        localFallback_ = Border();
        localFallback_.Background(themeBrush(L"ApplicationPageBackgroundThemeBrush"));
        localFallback_.Padding(Thickness{24, 24, 24, 24});
        auto fallback = StackPanel();
        fallback.Spacing(14);
        fallback.MaxWidth(460);
        fallback.HorizontalAlignment(HorizontalAlignment::Center);
        fallback.VerticalAlignment(VerticalAlignment::Center);
        fallbackLoadingRing_ = ProgressRing();
        fallbackLoadingRing_.Width(28);
        fallbackLoadingRing_.Height(28);
        fallbackLoadingRing_.IsActive(true);
        fallbackLoadingRing_.HorizontalAlignment(HorizontalAlignment::Center);
        fallback.Children().Append(fallbackLoadingRing_);
        fallbackHeading_ = TextBlock();
        fallbackHeading_.Text(trH(StringId::CommonRecordings));
        styleText(fallbackHeading_, 20, FontWeights::SemiBold());
        fallbackHeading_.Visibility(Visibility::Collapsed);
        fallbackSubtitle_ = TextBlock();
        fallbackSubtitle_.Text(trH(StringId::FallbackSubtitle));
        styleText(fallbackSubtitle_, 13, FontWeights::Normal(), true);
        fallbackSubtitle_.Visibility(Visibility::Collapsed);
        auto statusCard = StackPanel();
        statusCard.Spacing(6);
        fallbackCabinetTitle_ = TextBlock();
        fallbackCabinetTitle_.Text(trH(StringId::FallbackLoadingMeetingsTitle));
        styleText(fallbackCabinetTitle_, 15, FontWeights::SemiBold());
        fallbackCabinetTitle_.HorizontalAlignment(HorizontalAlignment::Center);
        fallbackCabinetDetail_ = TextBlock();
        fallbackCabinetDetail_.Text(trH(StringId::FallbackLoadingMeetingsDetail));
        styleText(fallbackCabinetDetail_, 13, FontWeights::Normal(), true);
        fallbackCabinetDetail_.HorizontalAlignment(HorizontalAlignment::Center);
        statusCard.Children().Append(fallbackCabinetTitle_);
        statusCard.Children().Append(fallbackCabinetDetail_);
        fallback.Children().Append(fallbackHeading_);
        fallback.Children().Append(fallbackSubtitle_);
        fallback.Children().Append(card(statusCard, 18));
        fallbackActionsRow_ = StackPanel();
        fallbackActionsRow_.Orientation(Orientation::Horizontal);
        fallbackActionsRow_.Spacing(8);
        fallbackActionsRow_.HorizontalAlignment(HorizontalAlignment::Center);
        fallbackActionsRow_.Visibility(Visibility::Collapsed);
        fallbackCabinetAction_ = styledButton(tr(StringId::FallbackRetryLoad), true);
        fallbackCabinetAction_.Click([this](auto const&, auto const&) {
            cancelPendingSharedActivation();
            if (cabinet_) {
                auto& host = cabinet_->webView();
                if (host.pendingAuthRecovery() != graf::windows::WebResponseDecision::ignore) {
                    fallbackCabinetAction_.IsEnabled(false);
                    if (host.navigate(host.recoveryUrl()).decision != graf::windows::RouteDecision::allow)
                        fallbackCabinetAction_.IsEnabled(true);
                } else host.reload();
            } else initializeWebView();
        });
        setAccessible(fallbackCabinetAction_, tr(StringId::FallbackRetryLoadA11y), tr(StringId::FallbackRetryLoadHelp));
        fallbackActionsRow_.Children().Append(fallbackCabinetAction_);
        fallbackWebViewDownloadButton_ = styledButton(tr(StringId::FallbackInstallWebView2), true);
        fallbackWebViewDownloadButton_.Visibility(Visibility::Collapsed);
        fallbackWebViewDownloadButton_.Click([](auto const&, auto const&) {
            ShellExecuteW(
                nullptr,
                L"open",
                winrt::to_hstring(std::string(graf::windows::WindowsOnboardingState::kWebView2DownloadUrl)).c_str(),
                nullptr,
                nullptr,
                SW_SHOWNORMAL);
        });
        setAccessible(fallbackWebViewDownloadButton_, tr(StringId::FallbackInstallWebView2A11y));
        fallbackActionsRow_.Children().Append(fallbackWebViewDownloadButton_);
        fallbackLocalSettingsButton_ = styledButton(tr(StringId::FallbackLocalSettings));
        fallbackLocalSettingsButton_.Click([this](auto const&, auto const&) { openNativeSettings(); });
        setAccessible(fallbackLocalSettingsButton_, tr(StringId::FallbackLocalSettings));
        fallbackActionsRow_.Children().Append(fallbackLocalSettingsButton_);
        fallback.Children().Append(fallbackActionsRow_);
        localFallback_.Child(fallback);
        localFallback_.Visibility(Visibility::Visible);
        meetingsSurface_.Children().Append(localFallback_);
        content_.Children().Append(meetingsSurface_);
    }

    void initializeWebView() {
        if (webViewAttached_ || !meetingsSurface_ || !webView_) return;
        try {
            configureCabinet();
            cabinet_->attach(webView_);
            webViewAttached_ = true;
        } catch (...) {
            showCabinetFallback(tr(StringId::FallbackOpenFailedTitle), tr(StringId::FallbackOpenFailedDetail));
        }
    }


    void handleCabinetNavigation(graf::windows::RouteEvaluation evaluation) {
        if (evaluation.decision == graf::windows::RouteDecision::allow && evaluation.userInitiated)
            cancelPendingSharedActivation();
        if (evaluation.decision == graf::windows::RouteDecision::allow &&
            evaluation.kind == graf::windows::RouteKind::nativeSettings) {
            openNativeSettings();
            return;
        }
        if (evaluation.decision == graf::windows::RouteDecision::allow && localFallback_)
            hideCabinetFallback();
    }

    void configureCabinet() {
        cabinet_ = std::make_unique<graf::windows::CabinetWindow>();
        auto& host = cabinet_->webView();
        host.setSignInUrlBuilder([this](std::string_view plain) {
            if (!attribution_) return std::string(plain);
            const auto now = attributionNow();
            return graf::windows::applyingSignInQueryItems(plain, attribution_->current(now).handoff, now);
        });
        // Тема уже решена до создания среды: страница обязана увидеть ту же.
        host.setPreferredColorScheme(shellIsDark_);
        host.setWorkspaceZoom(zoomStore_.preference());
        host.setNavigationHandler([this](graf::windows::RouteEvaluation evaluation) {
            handleCabinetNavigation(std::move(evaluation));
        });
        host.setRuntimeHandler([this](graf::windows::WebRuntimeState state) {
            if (state != graf::windows::WebRuntimeState::ready && capture_ && pendingManualSend_)
                capture_->cancelProtectedManualSend(pendingManualSend_->ticket);
            if (state == graf::windows::WebRuntimeState::ready && capture_)
                (void)capture_->recover(graf::windows::RecoveryTrigger::authRecovered);
            applyRuntimeStateCopy(state);
            if (state == graf::windows::WebRuntimeState::ready) {
                publishOnboardingBridgeState(true);
                maybeAutoOpenOnboarding();
            }
        });
        host.setQuitHandler([this, alive = alive_]() {
            winrt::Microsoft::UI::Dispatching::DispatcherQueue dispatcher{nullptr};
            if (root_) dispatcher = root_.DispatcherQueue();
            else if (window_) dispatcher = window_.DispatcherQueue();
            if (!dispatcher) return;
            (void)dispatcher.TryEnqueue([this, alive]() {
                if (alive->load()) confirmQuitDuringRecording();
            });
        });
        host.setUpdateHandler([this] { openUpdateWindow(); });
        host.setAppUpdateAvailable(appUpdate_.available());
        host.setAuthSessionHandler([this](std::string token, bool currentCookieRead) {
            receiveAuthSession(std::move(token), currentCookieRead);
        });
        host.setCalendarJoinHandlers(
            [this](auto request) { beginDocumentCalendarJoin(std::move(request)); },
            [this](auto request) {
                if (calendarFlight_ && calendarFlight_->document &&
                    calendarFlight_->document->documentGeneration == request.documentGeneration &&
                    calendarFlight_->document->nonce == request.nonce &&
                    calendarFlight_->document->intent.requestId == request.intent.requestId &&
                    calendarFlight_->document->intent.eventId == request.intent.eventId) cancelCalendarJoin();
            });
        host.setVisibleRecordingsHandler([this](graf::windows::WebView2Host::VisibleRecordingsRequest request) {
            if (capture_) capture_->setVisibleRecordingItemIDs(request.ids, request.authGeneration);
        });
        host.setLocalRecordingHandler([this](auto request) {
            handleLocalRecording(request);
        });
        host.setDeletionSelectionHandler([this](graf::windows::WebView2Host::DeletionRequest request) {
            handleDeletionSelection(std::move(request));
        });
        host.setAppearanceHandler([this](std::string theme) { applyCabinetAppearance(theme); });
        host.setLanguageHandler([this](graf::windows::WebView2Host::LanguageAnnouncement announcement) {
            applyCabinetLanguage(announcement);
        });
        host.setNativeSettingsHandler([this](graf::windows::WebView2Host::NativeSettingsRequest request) {
            return answerNativeSettings(request);
        });
        host.setOnboardingActionHandler([this](std::string action) {
            handleOnboardingBridgeAction(action);
        });
        host.setDesktopAuthHandler([this](const graf::windows::WebView2Host::DesktopAuthRequest& request) {
            handleDesktopAuthRequest(request);
        });
        {
            const std::string mcpEndpoint = host.routePolicy().trustedOrigin() + "/mcp";
            graf::windows::AgentConnectorsService::Hooks connectorHooks;
            connectorHooks.bringAppToFront = [this, alive = alive_, dispatcher = window_.Content().DispatcherQueue()] {
                try {
                    (void)dispatcher.TryEnqueue([this, alive] {
                        if (!alive->load() || shuttingDown_ || exitRequested_ || !mainWindowHandle_) return;
                        ShowWindow(mainWindowHandle_, SW_RESTORE);
                        SetForegroundWindow(mainWindowHandle_);
                    });
                } catch (...) {}
            };
            agentConnectors_ = std::make_shared<graf::windows::AgentConnectorsService>(
                mcpEndpoint,
                "https://claude.ai/directory",
                "https://chatgpt.com/plugins",
                std::move(connectorHooks));
            host.setAgentConnectorsHandler(
                [this](const graf::windows::NativeSettingsBridge::AgentConnectorRequest& request,
                       graf::windows::WebView2Host::AgentConnectorsReply reply) {
                    handleAgentConnectorRequest(request, std::move(reply));
                },
                [this] { cancelAgentConnectorWork(false); });
        }
        host.setRecreateHandler([this] {
            if (shuttingDown_ || exitRequested_) return;
            std::uint32_t index = 0;
            if (!meetingsSurface_.Children().IndexOf(webView_, index)) return;
            const auto environment = cabinet_->webView().recreationEnvironment();
            meetingsSurface_.Children().RemoveAt(index);
            webView_ = WebView2();
            applyWebViewBackground(shellIsDark_);
            meetingsSurface_.Children().InsertAt(index, webView_);
            cabinet_->webView().attach(webView_, environment);
        });
        // Choose the pending reader (or the unchanged attribution login) before
        // attach() makes the first request. Warm delivery uses this same path.
        applyPendingActivation(false);
    }

    void synchronizeAuthGeneration() {
        if (!capture_) return;
        // Only native-confirmed tuples count. Unknown reads retain the last
        // known tuple; first-known is not a replacement and grants nothing here.
        if (const auto& account = capture_->currentAccount(); account) {
            if (sharedActivationAccount_ && (sharedActivationAccount_->userId != account->userId ||
                sharedActivationAccount_->workspaceId != account->workspaceId)) cancelPendingSharedActivation();
            sharedActivationAccount_ = account;
        }
        const auto generation = capture_->authGeneration();
        const bool changed = !observedAuthGeneration_ || *observedAuthGeneration_ != generation;
        const bool network = capture_->currentAccount().has_value();
        const bool lostNetwork = observedNetworkAccount_ && !network;
        observedAuthGeneration_ = generation; observedNetworkAccount_ = network;
        if (!changed && !lostNetwork) return;
        if (changed) cancelLocalAudioExport();
        if (cabinet_) cabinet_->webView().bindUserTimeAccount({}, {}, {}, {}, generation);
        cancelCalendarJoin();
        if (reminderCancellation_) reminderCancellation_->store(true);
        reminderRequestIdentity_ = {};
        resetSummarySync();
        if (reminders_) reminders_->invalidate();
        pendingReminderAction_.reset(); reminderFlightAction_.reset(); lastReminderRequest_ = 0;
    }

    void updateLocalRecordings() {
        if (!cabinet_ || !capture_) return;
        bindNotificationContext();
        const auto observation = capture_->localObservation();
        const auto& context = observation.contentContext;
        cabinet_->webView().setProtectedLocalRecordings(observation.value, observation.complete,
            context.origin, context.owner, context.workspace, capture_->authGeneration(), observation.timings,
            capture_->activeRecordingSession());
    }

    // The cabinet's theme setting decides the appearance of the native surfaces.
    // What follows the page is what the system draws — menus, dialogs, scrollbars,
    // control chrome — because the shell's own colours are the shipped dark design
    // tokens on both platforms. `system` is the default the app starts with, so a
    // page that has not chosen one changes nothing.
    void applyCabinetAppearance(const std::string& theme) {
        // The same cabinet choice can resolve differently after a system change.
        announcedAppearance_ = theme;
        const bool isDark = graf::windows::resolveShellIsDark(theme, systemThemeIsDark());
        const bool highContrast = shellHighContrast();
        if (isDark == shellIsDark_ && highContrast == shellHighContrast_ && root_) return;
        shellIsDark_ = isDark;
        shellHighContrast_ = highContrast;
        refreshShellPalette(isDark, true);
        if (capture_) capture_->notificationCard().setDarkTheme(isDark);
        if (floatingPill_) floatingPill_->setDarkTheme(isDark);
        // Страница узнаёт системную тему из `prefers-color-scheme`: без этого
        // кабинет с оформлением «системная» рисуется тёмным на светлом окне.
        if (cabinet_) cabinet_->webView().setPreferredColorScheme(isDark);
        applyWebViewBackground(isDark);
        applyFlyoutPresenterTheme();
        lastRecordNeedsPermissionInitialized_ = false;
        lastPauseVisualInitialized_ = false;
        if (problemAttentionButton_) {
            if (highContrast) {
                problemAttentionButton_.ClearValue(Control::BackgroundProperty());
                problemAttentionButton_.ClearValue(Control::ForegroundProperty());
            } else {
                problemAttentionButton_.Background(themeBrush(L"GrafWarningTintBrush"));
                problemAttentionButton_.Foreground(themeBrush(L"GrafWarningBrush"));
            }
        }
        if (recordButton_ && recordingOptionsButton_) {
            const bool needsSetup = capture_ && !capture_->microphonePermissionGranted() && !capture_->allowSystemAudioOnly();
            styleSplitButtonMode(recordButton_, needsSetup);
            styleSplitButtonMode(recordingOptionsButton_, needsSetup);
        }
        const auto requested = isDark ? ElementTheme::Dark : ElementTheme::Light;
        // Заголовки окон рисует система: без явных цветов они остаются светлыми.
        if (window_) {
            applyWindowChrome(nativeWindowHandle(window_), isDark);
            if (winrt::Microsoft::UI::Windowing::AppWindowTitleBar::IsCustomizationSupported()) {
                graf::windows::applyTitleBarChrome(window_.AppWindow().TitleBar(), isDark, highContrast);
            }
        }
        if (settingsWindow_) applyWindowChrome(nativeWindowHandle(settingsWindow_), isDark);
        if (updateWindow_) {
            updateContent_.RequestedTheme(requested);
            applyWindowChrome(nativeWindowHandle(updateWindow_), isDark);
        }
        if (indicatorWindow_) applyWindowChrome(nativeWindowHandle(indicatorWindow_), isDark);
        if (root_) root_.RequestedTheme(requested);
        // Собственные окна и всплывающие панели приложения следуют той же теме.
        if (recordingFlyoutContent_) recordingFlyoutContent_.RequestedTheme(requested);
        if (settingsContent_) settingsContent_.RequestedTheme(requested);
        if (indicatorPanel_) indicatorPanel_.RequestedTheme(requested);
        if (onboardingOverlay_) onboardingOverlay_.RequestedTheme(requested);
        if (permissionCompanion_.visible()) {
            permissionCompanion_.update({
                appDisplayName_,
                capture_ && capture_->microphonePermissionGranted(),
                isDark
            });
        }
    }

    bool playbackDocumentCurrent(const graf::windows::WebView2Host::LocalRecordingRequest& request,
                                 std::uint64_t epoch) const {
        return capture_ && cabinet_ && !shuttingDown_ && !exitRequested_ && !capture_->updateAdmissionBlocked() &&
            capture_->authGeneration() == epoch &&
            cabinet_->webView().localPlaybackDocumentCurrent(request.documentGeneration, request.nonce);
    }

    void cancelLocalAudioExport() noexcept {
        audioExportDialogCompleted_ = false;
        if (audioExportPanel_) {
            try { audioExportPanel_->close(); } catch (...) {}
            audioExportPanel_.reset();
        }
        pendingAudioExportName_.clear();
        if (pendingAudioExportId_ && capture_) {
            try { capture_->cancelAudioExport(*pendingAudioExportId_); } catch (...) {}
            try { capture_->clearAudioExportObservation(*pendingAudioExportId_); } catch (...) {}
        }
        pendingAudioExportId_.reset();
    }

    void pollLocalAudioExport() {
        if (audioExportDialogCompleted_) {
            audioExportDialogCompleted_ = false;
            audioExportPanel_.reset();
        }
        if (!capture_ || !pendingAudioExportId_) return;
        const auto obs = capture_->audioExportObservation();
        if (obs.id != *pendingAudioExportId_ ||
            obs.status == graf::windows::NativeCapture::AudioExportStatus::idle ||
            obs.status == graf::windows::NativeCapture::AudioExportStatus::inProgress) return;
        capture_->clearAudioExportObservation(obs.id);
        pendingAudioExportId_.reset();
        const auto savedName = std::move(pendingAudioExportName_);
        pendingAudioExportName_.clear();
        switch (obs.status) {
        case graf::windows::NativeCapture::AudioExportStatus::saved:
            localActionNotice_ = savedName.empty()
                ? tr(StringId::LocalExportSaved)
                : AppStrings::Format(StringId::LocalExportSavedNamed, {savedName});
            break;
        case graf::windows::NativeCapture::AudioExportStatus::invalidPackage:
            localActionNotice_ = tr(StringId::LocalExportInvalidPackage);
            break;
        case graf::windows::NativeCapture::AudioExportStatus::nameConflict:
            localActionNotice_ = tr(StringId::LocalExportNameConflict);
            break;
        case graf::windows::NativeCapture::AudioExportStatus::unavailableLocation:
            localActionNotice_ = tr(StringId::LocalExportUnavailableLocation);
            break;
        case graf::windows::NativeCapture::AudioExportStatus::cancelled:
            break;
        default:
            localActionNotice_ = tr(StringId::LocalExportFailed);
            break;
        }
    }

    void handleLocalRecording(const graf::windows::WebView2Host::LocalRecordingRequest& request) {
        const auto& action = request.action;
        const auto& id = request.id;
        if (!capture_ || shuttingDown_ || exitRequested_) return;
        if (action == "save") {
            const auto epoch = capture_->authGeneration();
            if (!playbackDocumentCurrent(request, epoch) || pendingAudioExportId_ || audioExportPanel_ ||
                !cabinet_->webView().localRecordingActionAllowed(action, id)) return;
            const auto observation = capture_->localObservation();
            if (!observation.complete || !observation.value) {
                localActionNotice_ = capture_->custodySummary();
                return;
            }
            const auto& rows = observation.value->items();
            const auto row = std::find_if(rows.begin(), rows.end(),
                [&](const auto& value) { return std::string_view(value.localRecordingId) == id; });
            if (row == rows.end()) return;
            const auto rowIndex = static_cast<std::size_t>(row - rows.begin());
            std::string suggestedUtf8 = "meeting-review.m4a";
            if (observation.timings && rowIndex < observation.timings->rows.size() &&
                observation.timings->rows[rowIndex] && observation.timings->rows[rowIndex]->fileStemLength > 0) {
                suggestedUtf8 = std::string(observation.timings->rows[rowIndex]->fileStemView()) + ".m4a";
            }
            const int wideLen = MultiByteToWideChar(CP_UTF8, 0, suggestedUtf8.data(),
                static_cast<int>(suggestedUtf8.size()), nullptr, 0);
            std::wstring suggestedWide = L"meeting-review.m4a";
            if (wideLen > 0) {
                suggestedWide.assign(static_cast<std::size_t>(wideLen), L'\0');
                (void)MultiByteToWideChar(CP_UTF8, 0, suggestedUtf8.data(),
                    static_cast<int>(suggestedUtf8.size()), suggestedWide.data(), wideLen);
            }
            const auto snapshot = observation.value;
            const auto targetId = id;
            audioExportPanel_ = graf::windows::ExportSavePanel::open(mainWindowHandle_, suggestedWide,
                [this, request, epoch, snapshot, targetId](std::optional<std::wstring> pickedPath, bool cancelledByUser) {
                    audioExportDialogCompleted_ = true;
                    if (!pickedPath) {
                        if (!cancelledByUser) localActionNotice_ = tr(StringId::LocalExportChoosePathFailed);
                        return;
                    }
                    if (!playbackDocumentCurrent(request, epoch) || pendingAudioExportId_ ||
                        !cabinet_->webView().localRecordingActionAllowed("save", targetId)) {
                        localActionNotice_ = tr(StringId::LocalExportStateChanged);
                        return;
                    }
                    const std::filesystem::path dest(*pickedPath);
                    pendingAudioExportName_ = dest.filename().wstring();
                    pendingAudioExportId_ = capture_->requestProtectedAudioExport(snapshot, targetId, epoch, dest);
                    if (pendingAudioExportId_) {
                        localActionNotice_ = tr(StringId::LocalExportSaving);
                    } else {
                        pendingAudioExportName_.clear();
                        localActionNotice_ = tr(StringId::LocalExportUnavailableBusy);
                    }
                });
            if (!audioExportPanel_) {
                localActionNotice_ = tr(StringId::LocalExportDialogOpenFailed);
            }
            return;
        }
        if (action == "send") {
            const auto epoch = capture_->authGeneration();
            if (!playbackDocumentCurrent(request, epoch) || pendingManualSend_ ||
                !cabinet_->webView().localRecordingActionAllowed(action, id)) return;
            if (capture_->authSessionToken().empty()) {
                cancelPendingSharedActivation();
                (void)cabinet_->open(cabinet_->webView().signInUrl());
                localActionNotice_ = tr(StringId::LocalSendSignIn);
            } else if (!capture_->currentAccount()) {
                localActionNotice_ = tr(StringId::LocalSendAccountUnconfirmed);
            } else {
                const auto observation = capture_->localObservation();
                if (!observation.complete || !observation.value) {
                    localActionNotice_ = capture_->custodySummary(); return;
                }
                const auto& rows = observation.value->items();
                const auto row = std::find_if(rows.begin(), rows.end(), [&](const auto& value) { return std::string_view(value.localRecordingId) == id; });
                if (row == rows.end()) return;
                const bool claim = graf::windows::isPreparedUnownedRecording(*row);
                auto send = [this, request, epoch, snapshot = observation.value, claim] {
                    if (!playbackDocumentCurrent(request, epoch) || pendingManualSend_ ||
                        !cabinet_->webView().localRecordingActionAllowed("send", request.id)) return;
                    const auto current = capture_->localObservation();
                    if (!current.complete || current.value != snapshot) {
                        localActionNotice_ = tr(StringId::LocalSendStateChanged); return;
                    }
                    PendingLocalAction pending{request, epoch, 0};
                    const auto ticket = capture_->requestProtectedManualSend(current.value, request.id, epoch, claim);
                    if (ticket) {
                        pending.ticket = ticket->id;
                        pendingManualSend_ = std::move(pending);
                        localActionNotice_ = tr(StringId::LocalSendSavingRequest);
                    } else localActionNotice_ = tr(StringId::LocalSendRejected);
                };
                if (claim) {
                    confirmLocalAction(trH(StringId::LocalClaimDialogTitle),
                        trH(StringId::LocalClaimDialogBody),
                        trH(StringId::LocalClaimDialogPrimary), std::move(send));
                } else send();
            }
            return;
        }
        if (action == "delete") {
            const auto epoch = capture_->authGeneration();
            if (!playbackDocumentCurrent(request, epoch) || pendingLocalRemoval_ ||
                !cabinet_->webView().localRecordingActionAllowed(action, id)) return;
            const auto observation = capture_->localObservation();
            if (!observation.complete || !observation.value) { localActionNotice_ = capture_->custodySummary(); return; }
            if (capture_->uploadsBusy() || capture_->indicator().visible || pendingAudioExportId_ || audioExportPanel_) {
                localActionNotice_ = tr(StringId::LocalDeleteBusy);
                return;
            }
            confirmLocalAction(trH(StringId::LocalDeleteDialogTitle),
                trH(StringId::LocalDeleteDialogBody),
                trH(StringId::LocalDeleteDialogPrimary), [this, request, epoch, snapshot = observation.value] {
                    if (!playbackDocumentCurrent(request, epoch) || pendingLocalRemoval_ ||
                        !cabinet_->webView().localRecordingActionAllowed("delete", request.id)) return;
                    PendingLocalAction pending{request, epoch, 0}; // No owning copy after accepted intent.
                    const auto ticket = capture_->requestProtectedLocalRemoval(snapshot, request.id, epoch);
                    if (ticket) {
                        pending.ticket = ticket->id;
                        pendingLocalRemoval_ = std::move(pending);
                        localActionNotice_ = tr(StringId::LocalDeleteDeletingNotice);
                    } else localActionNotice_ = tr(StringId::LocalDeleteStateChangedRefresh);
                });
        }
    }

    void pollLocalRecordingSend() {
        if (!pendingManualSend_) return;
        const auto request = std::get_if<graf::windows::WebView2Host::LocalRecordingRequest>(&pendingManualSend_->source);
        if (!request || !playbackDocumentCurrent(*request, pendingManualSend_->epoch)) {
            if (capture_) capture_->cancelProtectedManualSend(pendingManualSend_->ticket);
            if (localActionNotice_ == AppStrings::Text(StringId::LocalSendSavingRequest, AppLocale::Ru) ||
                localActionNotice_ == AppStrings::Text(StringId::LocalSendSavingRequest, AppLocale::En))
                localActionNotice_.clear(); // Preserve a newer notice from another action; storage truth is still pending.
            pendingManualSend_.reset(); return; // Storage still adopts truth; stale UI has no capability.
        }
        const auto ticket = capture_->protectedManualSendTicket(pendingManualSend_->ticket);
        if (!ticket || ticket->state == NativeCapture::QueueTicketState::pending) return;
        localActionNotice_ = ticket->state == NativeCapture::QueueTicketState::committed && ticket->error == graf::windows::CustodyFileError::none
            ? tr(StringId::LocalSendCommitted)
            : tr(StringId::LocalSendCommitFailed);
        pendingManualSend_.reset();
    }

    void pollLocalRecordingRemoval() {
        if (!capture_ || !pendingLocalRemoval_) return;
        const auto web = std::get_if<graf::windows::WebView2Host::LocalRecordingRequest>(&pendingLocalRemoval_->source);
        const auto native = std::get_if<ProblemTarget>(&pendingLocalRemoval_->source);
        const bool current = web ? playbackDocumentCurrent(*web, pendingLocalRemoval_->epoch)
            : native && native->authGeneration == pendingLocalRemoval_->epoch &&
                nativeLocalRemovalContextCurrent(*native, pendingLocalRemoval_->selectionRevision);
        if (!current && (localActionNotice_ == AppStrings::Text(StringId::LocalDeleteDeletingNotice, AppLocale::Ru) ||
                localActionNotice_ == AppStrings::Text(StringId::LocalDeleteDeletingNotice, AppLocale::En)))
            localActionNotice_.clear();
        // Always consume the native completion, even for a stale document. The
        // adopted intent belongs to the native owner, not the page's lifetime.
        const auto result = capture_->takeProtectedDeletionCompletion(pendingLocalRemoval_->ticket);
        if (!result) return;
        pendingLocalRemoval_.reset(); // Consumed scalar result cannot be polled again if notice allocation fails.
        if (current) localActionNotice_ = result->unknown
            ? tr(StringId::LocalDeleteResultUnknown)
            : !result->saved
            ? tr(StringId::LocalDeleteSaveFailed)
            : result->accepted == 1 && result->pending == 0
            ? tr(StringId::LocalDeleteCompleted)
            : tr(StringId::LocalDeletePending);
    }

    // The shell retains only the charged reply address. NativeCapture owns the
    // intent -> HTTP -> answer -> storage ACK chain, independently of this page.
    void handleDeletionSelection(graf::windows::WebView2Host::DeletionRequest request) {
        if (!cabinet_ || !capture_ || shuttingDown_) return;
        if (exitRequested_ || deletionSelectionsInFlight_ || capture_->updateAdmissionBlocked()) {
            cabinet_->webView().completeDeletionSelection(request, {});
            return;
        }
        try {
            graf::windows::CustodyString requestId{std::string_view(request.selection.requestId)};
            graf::windows::ProtectedDeletionTargets targets;
            targets.reserve(request.targets.size());
            for (const auto& target : request.targets) targets.push_back({target.target,
                graf::windows::CustodyString(std::string_view(target.targetId))});
            const auto ticket = capture_->beginProtectedDeletionSelection(std::move(targets));
            if (ticket) {
                deletionRequestId_ = std::move(requestId);
                deletionDocumentGeneration_ = request.documentGeneration;
                deletionJobId_ = ticket->id;
                ++deletionSelectionsInFlight_;
                return;
            }
        } catch (...) {
            // Pre-admission allocation refusal is not a saved deletion.
        }
        cabinet_->webView().completeDeletionSelection(request, {});
    }

    // Network, durable intent, native purge and ACK share the owned continuation.
    void startLocalPurgePass() {
        if (capture_ && !shuttingDown_ && !exitRequested_) (void)capture_->beginProtectedLocalPurgePass();
    }
    void pollDeletionSelection() {
        if (!capture_ || !deletionJobId_ || deletionReplyCalling_) return;
        if (!deletionReply_) deletionReply_ = capture_->takeProtectedDeletionCompletion(deletionJobId_);
        if (!deletionReply_) return;
        const CustodyMutationScope calling(deletionReplyCalling_);
        const auto& result = *deletionReply_;
        const bool deliver = cabinet_ && !shuttingDown_ && !exitRequested_ && !capture_->updateAdmissionBlocked() &&
            result.epoch == capture_->authGeneration() && capture_->currentAccount();
        if (deliver) try {
            graf::windows::CabinetDeletionOutcome reply;
            reply.saved = result.saved; reply.unknown = result.unknown;
            reply.accepted = result.accepted; reply.pending = result.pending; reply.rejected = result.rejected;
            if (!cabinet_->webView().completeDeletionSelection(deletionDocumentGeneration_, deletionRequestId_, reply)) return;
        } catch (...) { return; } // Retry only delivery, never HTTP/storage; retain address and result.
        deletionJobId_ = deletionDocumentGeneration_ = 0;
        deletionRequestId_.clear(); deletionReply_.reset();
        deletionSelectionsInFlight_ = 0;
    }

    [[nodiscard]] bool calendarDialogOpen() const {
        return static_cast<bool>(calendarDialog_ || calendarDialogOperation_);
    }

    void confirmLocalAction(hstring title, hstring body, hstring button, std::function<void()> confirmed) {
        if (shuttingDown_ || exitRequested_ || !capture_ || !root_ || !root_.XamlRoot() ||
            localActionDialogOpen_->load() || permissionDialogOpen_->load() || quitDialogOpen_->load() ||
            calendarDialogOpen()) return;
        ContentDialog dialog;
        dialog.XamlRoot(root_.XamlRoot());
        dialog.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);
        dialog.Title(box_value(title));
        dialog.Content(box_value(body));
        dialog.PrimaryButtonText(button);
        dialog.CloseButtonText(trH(StringId::CommonCancel));
        dialog.DefaultButton(ContentDialogButton::Close);
        const auto dispatcher = root_.DispatcherQueue();
        const auto alive = alive_;
        const auto localActionOpen = localActionDialogOpen_;
        localActionOpen->store(true);
        try {
            dialog.ShowAsync().Completed([this, alive, localActionOpen, dispatcher, confirmed = std::move(confirmed)](auto const& operation, auto const&) {
                if (!dispatcher) {
                    localActionOpen->store(false);
                    return;
                }
                const bool queued = dispatcher.TryEnqueue([this, alive, localActionOpen, operation, confirmed] {
                    localActionOpen->store(false);
                    if (!alive->load()) return;
                    try {
                        if (operation.GetResults() == ContentDialogResult::Primary) {
                            if (exitRequested_ || !capture_)
                                localActionNotice_ = tr(StringId::ConfirmActionClosing);
                            else if (capture_->updateAdmissionBlocked())
                                localActionNotice_ = tr(StringId::ConfirmActionUpdating);
                            else confirmed();
                        }
                        updateLocalRecordings();
                    } catch (...) { localActionNotice_ = tr(StringId::ConfirmActionFailed); }
                });
                if (!queued) localActionOpen->store(false);
            });
        } catch (...) { localActionOpen->store(false); localActionNotice_ = tr(StringId::ConfirmActionCloseOtherDialog); }
    }

    void showCabinetFallback(std::wstring title, std::wstring detail) {
        fallbackCabinetTitle_.Text(std::move(title));
        fallbackCabinetDetail_.Text(std::move(detail));
        fallbackCabinetAction_.Content(winrt::box_value(trH(StringId::FallbackRetryLoad)));
        fallbackCabinetAction_.IsEnabled(true);
        setAccessible(fallbackCabinetAction_, tr(StringId::FallbackRetryLoadA11y), tr(StringId::FallbackRetryLoadHelp));
        localFallback_.Visibility(Visibility::Visible);
    }

    void hideCabinetFallback() {
        webView_.Visibility(Visibility::Visible);
        localFallback_.Visibility(Visibility::Collapsed);
    }

    void openNativeSettings() {
        if (const auto window = settingsWindow_) {
            window.Activate();
            return;
        }
        settingsWindow_ = Window();
        settingsWindow_.AppWindow().Title(trH(StringId::SettingsWindowTitle));
            applyWindowIcon(settingsWindow_);
        // Размер ставится после активации: тогда масштаб окна уже известен.

        auto settingsLayout = Grid();
        settingsContent_ = settingsLayout;
        settingsLayout.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);
        settingsLayout.Background(themeBrush(L"ApplicationPageBackgroundThemeBrush"));
        auto sidebarColumn = ColumnDefinition();
        sidebarColumn.Width(GridLengthHelper::FromValueAndType(176.0, GridUnitType::Pixel));
        settingsLayout.ColumnDefinitions().Append(sidebarColumn);
        settingsLayout.ColumnDefinitions().Append(ColumnDefinition());
        auto sidebar = Border();
        sidebar.Background(themeBrush(L"LayerFillColorDefaultBrush"));
        sidebar.Padding(Thickness{14, 16, 14, 16});
        sidebar.BorderBrush(themeBrush(L"GrafLineSoftBrush"));
        sidebar.BorderThickness(Thickness{0, 0, 1, 0});
        auto sidebarBody = StackPanel();
        sidebarBody.Spacing(14);
        auto back = iconButton(Symbol::Back, tr(StringId::CommonBack));
        back.HorizontalAlignment(HorizontalAlignment::Left);
        back.Click([this](auto const&, auto const&) { if (settingsWindow_) settingsWindow_.Close(); });
        setAccessible(back, tr(StringId::CommonBack));
        sidebarBody.Children().Append(back);
        auto sidebarTitle = TextBlock();
        sidebarTitle.Text(trH(StringId::CommonMeetings));
        styleText(sidebarTitle, 12, FontWeights::SemiBold(), true);
        sidebarBody.Children().Append(sidebarTitle);
        auto sidebarPage = TextBlock();
        sidebarPage.Text(trH(StringId::CommonAutoRecord));
        styleText(sidebarPage, 13, FontWeights::SemiBold());
        auto sidebarPageSurface = Border();
        sidebarPageSurface.Padding(Thickness{10, 8, 10, 8});
        sidebarPageSurface.CornerRadius(CornerRadius{8, 8, 8, 8});
        sidebarPageSurface.Background(themeBrush(L"CardBackgroundFillColorDefaultBrush"));
        sidebarPageSurface.Child(sidebarPage);
        setAccessible(sidebarPageSurface, tr(StringId::CommonAutoRecord));
        sidebarBody.Children().Append(sidebarPageSurface);
        sidebar.Child(sidebarBody);
        settingsLayout.Children().Append(sidebar);
        auto scroll = ScrollViewer();
        auto body = StackPanel();
        body.Margin(Thickness{28, 24, 28, 24});
        body.Spacing(16);
        auto title = TextBlock();
        title.Text(trH(StringId::CommonAutoRecord));
        styleText(title, 26, FontWeights::SemiBold());
        body.Children().Append(title);
        auto applications = TextBlock();
        applications.Text(trH(StringId::SettingsApplicationsHeading));
        styleText(applications, 16, FontWeights::SemiBold());
        body.Children().Append(applications);
        automaticPreferencePickers_.clear();
        bulkAutomaticPreference_ = automaticPreferencePicker(tr(StringId::SettingsAllAppsPicker), std::nullopt);
        body.Children().Append(bulkAutomaticPreference_);
        const auto settings = automaticPolicy_.settings();
        for (const auto& application : settings.applications) {
            auto picker = automaticPreferencePicker(deviceDisplayName(application.target.displayName), application.target);
            automaticPreferencePickers_.emplace_back(application.target, picker);
            body.Children().Append(picker);
        }
        if (settings.applications.empty()) {
            auto empty = TextBlock();
            empty.Text(trH(StringId::SettingsEmptyRegistry));
            styleText(empty, 13);
            body.Children().Append(empty);
        }
        auto rules = TextBlock();
        rules.Text(trH(StringId::SettingsAutoRecordRulesHint));
        styleText(rules, 12);
        body.Children().Append(rules);
        automaticSettingsError_ = TextBlock();
        styleText(automaticSettingsError_, 12);
        body.Children().Append(automaticSettingsError_);
        refreshAutomaticSettings();
        auto telemetryTitle = TextBlock();
        telemetryTitle.Text(trH(StringId::SettingsTelemetryTitle));
        styleText(telemetryTitle, 16, FontWeights::SemiBold());
        body.Children().Append(telemetryTitle);
        telemetryUploadToggle_ = CheckBox();
        telemetryUploadToggle_.Content(box_value(trH(StringId::SettingsTelemetryToggle)));
        setAccessible(telemetryUploadToggle_, tr(StringId::SettingsTelemetryToggle));
        updatingTelemetryPreference_ = true;
        telemetryUploadToggle_.IsChecked(meetingTelemetryUploadAllowed_);
        updatingTelemetryPreference_ = false;
        const auto onTelemetryChanged = [this](auto const& sender, auto const&) {
            if (updatingTelemetryPreference_) return;
            const auto checked = sender.template as<CheckBox>().IsChecked();
            const bool enabled = checked && checked.Value();
            const bool saved = telemetryPrefStore_.write ? telemetryPrefStore_.write(enabled) : false;
            meetingTelemetryUploadAllowed_ = enabled;
            if (!enabled) {
                telemetrySync_.clearPendingSignals();
            }
            if (telemetrySettingsError_) {
                telemetrySettingsError_.Text(saved ? hstring(L"") : trH(StringId::SettingsTelemetrySaveError));
                telemetrySettingsError_.Visibility(saved ? Visibility::Collapsed : Visibility::Visible);
            }
        };
        telemetryUploadToggle_.Checked(onTelemetryChanged);
        telemetryUploadToggle_.Unchecked(onTelemetryChanged);
        body.Children().Append(telemetryUploadToggle_);
        auto telemetryDetail = TextBlock();
        telemetryDetail.Text(trH(StringId::SettingsTelemetryDetail));
        styleText(telemetryDetail, 12);
        body.Children().Append(telemetryDetail);
        telemetrySettingsError_ = TextBlock();
        styleText(telemetrySettingsError_, 12);
        telemetrySettingsError_.Visibility(Visibility::Collapsed);
        body.Children().Append(telemetrySettingsError_);
        auto browserBridgeTitle = TextBlock();
        browserBridgeTitle.Text(trH(StringId::SettingsBrowserBridgeTitle));
        styleText(browserBridgeTitle, 16, FontWeights::SemiBold());
        body.Children().Append(browserBridgeTitle);
        auto browserBridgeDesc = TextBlock();
        browserBridgeDesc.Text(trH(StringId::SettingsBrowserBridgeDesc));
        styleText(browserBridgeDesc, 12);
        body.Children().Append(browserBridgeDesc);
        browserBridgeStatusText_ = TextBlock();
        styleText(browserBridgeStatusText_, 12);
        browserBridgeStatusText_.Text(winrt::to_hstring(browserBridgeStatus_.summaryUtf8()));
        body.Children().Append(browserBridgeStatusText_);
        auto refreshBridgeButton = styledButton(tr(StringId::SettingsBrowserBridgeRefresh));
        refreshBridgeButton.Click([this](auto const&, auto const&) {
            provisionBrowserBridgeIfNeeded(true);
        });
        body.Children().Append(refreshBridgeButton);
        auto notificationTitle = TextBlock();
        notificationTitle.Text(trH(StringId::SettingsNotificationsTitle));
        styleText(notificationTitle, 16, FontWeights::SemiBold());
        body.Children().Append(notificationTitle);
        auto notificationDetail = TextBlock();
        notificationDetail.Text(trH(StringId::SettingsNotificationsDetail));
        styleText(notificationDetail, 13);
        body.Children().Append(notificationDetail);
        localNotificationToggles_.clear();
        for (const auto& [field, label] : std::vector<std::pair<std::string, std::wstring>>{
                 {"reminders", tr(StringId::SettingsToggleReminders)},
                 {"showTitles", tr(StringId::SettingsToggleShowTitles)},
                 {"showShortRecordings", tr(StringId::SettingsToggleShowShort)},
                 {"showSummaryReady", tr(StringId::SettingsToggleShowSummary)},
                 {"sound", tr(StringId::SettingsToggleSound)},
                 {"quiet", tr(StringId::SettingsToggleQuiet)}}) {
            CheckBox toggle;
            toggle.Content(box_value(label));
            setAccessible(toggle, label);
            const auto changed = [this, field](auto const& sender, auto const&) {
                if (updatingLocalNotifications_) return;
                const auto value = sender.template as<CheckBox>().IsChecked();
                graf::windows::NativeSettingsBridge::NotificationRequest request;
                request.action = graf::windows::NativeSettingsBridge::NotificationAction::set;
                request.field = field;
                request.booleanValue = value && value.Value();
                applyLocalNotificationSetting(request);
            };
            toggle.Checked(changed);
            toggle.Unchecked(changed);
            localNotificationToggles_.emplace_back(field, toggle);
            body.Children().Append(toggle);
        }
        localNotificationOffset_ = ComboBox();
        localNotificationOffset_.Header(box_value(trH(StringId::SettingsWhenToRemind)));
        localNotificationOffset_.HorizontalAlignment(HorizontalAlignment::Stretch);
        setAccessible(localNotificationOffset_, tr(StringId::SettingsWhenToRemind));
        for (const auto id : {StringId::SettingsOffsetAtStart, StringId::SettingsOffsetOneMinute, StringId::SettingsOffsetFiveMinutes})
            localNotificationOffset_.Items().Append(box_value(trH(id)));
        localNotificationOffset_.SelectionChanged([this](auto const&, auto const&) {
            if (updatingLocalNotifications_) return;
            const auto index = localNotificationOffset_.SelectedIndex();
            if (index < 0 || index > 2) return;
            graf::windows::NativeSettingsBridge::NotificationRequest request;
            request.action = graf::windows::NativeSettingsBridge::NotificationAction::set;
            request.field = "offsetMinutes";
            request.offsetMinutes = index == 0 ? 0 : index == 1 ? 1 : 5;
            applyLocalNotificationSetting(request);
        });
        body.Children().Append(localNotificationOffset_);
        localNotificationTest_ = styledButton(tr(StringId::SettingsTestNotification));
        setAccessible(localNotificationTest_, tr(StringId::SettingsTestNotification));
        localNotificationTest_.Click([this](auto const&, auto const&) {
            graf::windows::NativeSettingsBridge::NotificationRequest request;
            request.action = graf::windows::NativeSettingsBridge::NotificationAction::test;
            applyLocalNotificationSetting(request);
        });
        body.Children().Append(localNotificationTest_);
        localNotificationStatus_ = TextBlock();
        styleText(localNotificationStatus_, 13);
        winrt::Microsoft::UI::Xaml::Automation::AutomationProperties::SetLiveSetting(localNotificationStatus_,
            winrt::Microsoft::UI::Xaml::Automation::Peers::AutomationLiveSetting::Polite);
        body.Children().Append(localNotificationStatus_);
        refreshLocalNotificationSettings();
        auto permissionTitle = TextBlock();
        permissionTitle.Text(trH(StringId::SettingsWindowsPermissionsTitle));
        styleText(permissionTitle, 16, FontWeights::SemiBold());
        body.Children().Append(permissionTitle);
        auto microphone = styledButton(tr(StringId::SettingsOpenMicPrivacy));
        microphone.Click([](auto const&, auto const&) {
            ShellExecuteW(nullptr, L"open", L"ms-settings:privacy-microphone", nullptr, nullptr, SW_SHOWNORMAL);
        });
        setAccessible(microphone, tr(StringId::SettingsOpenMicPrivacy));
        body.Children().Append(microphone);
        auto sound = styledButton(tr(StringId::SettingsOpenSoundSettings));
        sound.Click([](auto const&, auto const&) {
            ShellExecuteW(nullptr, L"open", L"ms-settings:sound", nullptr, nullptr, SW_SHOWNORMAL);
        });
        setAccessible(sound, tr(StringId::SettingsOpenSoundSettings));
        body.Children().Append(sound);
        auto account = styledButton(tr(StringId::SettingsOpenAccountInCabinet));
        account.Click([this](auto const&, auto const&) {
            cancelPendingSharedActivation();
            if (webCabinetReachable() && cabinet_ &&
                cabinet_->open(cabinet_->webView().routePolicy().trustedOrigin() + "/desktop/settings/account").decision == graf::windows::RouteDecision::allow) {
                if (settingsWindow_) settingsWindow_.Close();
                window_.Activate();
            } else {
                const std::wstring notice = tr(StringId::SettingsCabinetNotReady);
                localActionNotice_ = notice;
                problemBannerDismissed_ = false;
                openMainWindow();
                if (runtimeText_) {
                    runtimeText_.Text(winrt::hstring(notice));
                    runtimeText_.Visibility(Visibility::Visible);
                }
                refreshNativeState();
            }
        });
        setAccessible(account, tr(StringId::SettingsOpenAccountA11y));
        body.Children().Append(account);
        auto note = TextBlock();
        note.Text(trH(StringId::SettingsAudioFooterNote));
        styleText(note, 12);
        body.Children().Append(card(note, 12));
        scroll.Content(body);
        Grid::SetColumn(scroll, 1);
        settingsLayout.Children().Append(scroll);
        settingsWindow_.Content(settingsLayout);
        // Окно открывается заново каждый раз: тему и заголовок берём из текущего
        // оформления, а не из того, что было при первом запуске.
        settingsLayout.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);
        applyWindowChrome(nativeWindowHandle(settingsWindow_), shellIsDark_);
        settingsWindow_.Closed([this](auto const&, auto const&) {
            settingsWindow_ = nullptr;
            bulkAutomaticPreference_ = nullptr;
            automaticPreferencePickers_.clear();
            automaticSettingsError_ = nullptr;
            telemetryUploadToggle_ = nullptr;
            telemetrySettingsError_ = nullptr;
            localNotificationToggles_.clear();
            localNotificationOffset_ = nullptr;
            localNotificationTest_ = nullptr;
            localNotificationStatus_ = nullptr;
        });
        const auto window = settingsWindow_;
        window.Activate();
        if (window == settingsWindow_) resizeWindowLogical(window, 760, 500, true);
    }

    void bindNotificationContext() {
        if (!reminders_ || !capture_) return;
        const auto account = capture_->currentAccount();
        if (cabinet_) {
            auto& host = cabinet_->webView();
            if (account && !shuttingDown_ && !exitRequested_) host.bindUserTimeAccount(
                graf::windows::DesktopHttpConfig{}.baseOrigin, account->userId, account->workspaceId,
                capture_->authSessionToken(), capture_->authGeneration());
            else host.bindUserTimeAccount({}, {}, {}, {}, capture_->authGeneration());
        }
        if (account) reminders_->bind(account->userId, account->workspaceId,
            graf::windows::DesktopHttpConfig{}.baseOrigin);
        else if (!reminders_->owner().empty()) reminders_->invalidate();
        if (problemContextEpoch_ != reminders_->epoch() || problemAuthGeneration_ != capture_->authGeneration()) {
            pendingProblems_.clear();
            presentedProblem_.reset();
            selectedRecording_.reset();
            problemContextEpoch_ = reminders_->epoch();
            problemAuthGeneration_ = capture_->authGeneration();
            refreshSelectedRecording();
            // A settings read may finish before the native account is confirmed.
            if (cabinet_) cabinet_->webView().refreshNativeSettings();
        }
    }

    void setLocalNotificationStatus(winrt::hstring const& text) {
        if (!localNotificationStatus_ || localNotificationStatus_.Text() == text) return;
        localNotificationStatus_.Text(text);
        try {
            using namespace winrt::Microsoft::UI::Xaml::Automation::Peers;
            if (const auto peer = FrameworkElementAutomationPeer::FromElement(localNotificationStatus_))
                peer.RaiseAutomationEvent(AutomationEvents::LiveRegionChanged);
        } catch (...) {} // Assistive client failure never alters the saved preference.
    }

    void refreshLocalNotificationSettings() {
        if (!localNotificationOffset_) return;
        bindNotificationContext();
        const bool editable = reminders_ && !reminders_->owner().empty();
        const auto preferences = reminders_ ? reminders_->preferences() : graf::windows::NotificationPreferences{};
        updatingLocalNotifications_ = true;
        for (const auto& [field, toggle] : localNotificationToggles_) {
            const auto value = field == "reminders" ? preferences.reminders
                : field == "showTitles" ? preferences.showTitles
                : field == "showShortRecordings" ? preferences.showShortRecordings
                : field == "showSummaryReady" ? preferences.showSummaryReady
                : field == "sound" ? preferences.sound
                : preferences.quiet;
            toggle.IsChecked(value);
            toggle.IsEnabled(editable);
        }
        localNotificationOffset_.SelectedIndex(preferences.offsetMinutes == 0 ? 0 : preferences.offsetMinutes == 1 ? 1 : 2);
        localNotificationOffset_.IsEnabled(editable && preferences.reminders);
        localNotificationTest_.IsEnabled(editable);
        updatingLocalNotifications_ = false;
        if (!editable) setLocalNotificationStatus(trH(StringId::ReminderSettingsSignInRequired));
        else if (localNotificationEpoch_ != reminders_->epoch()) setLocalNotificationStatus(L"");
        localNotificationEpoch_ = reminders_ ? reminders_->epoch() : 0;
    }

    void applyLocalNotificationSetting(const graf::windows::NativeSettingsBridge::NotificationRequest& request) {
        if (capture_ && capture_->updateAdmissionBlocked()) {
            refreshLocalNotificationSettings();
            setLocalNotificationStatus(trH(StringId::SettingsNotChangedUpdating));
            return;
        }
        const CustodyMutationScope mutation(shellMutations_);
        const auto displayedEpoch = localNotificationEpoch_;
        bindNotificationContext(); // never write using the previous account's context
        if (!reminders_ || !capture_ || !localNotificationStatus_) return;
        if (displayedEpoch != reminders_->epoch()) {
            refreshLocalNotificationSettings();
            setLocalNotificationStatus(trH(StringId::SettingsAccountChanged));
            return;
        }
        try {
            const std::string zone = cabinet_ ? cabinet_->webView().preferredUserTimeZone() : std::string{};
            const auto reply = reminders_->settings(request, reminderWallTime(), std::chrono::steady_clock::now(),
                capture_->indicator().visible, zone);
            const auto result = winrt::Windows::Data::Json::JsonObject::Parse(winrt::to_hstring(reply));
            refreshLocalNotificationSettings(); // failed save restores the persisted values
            setLocalNotificationStatus(result.HasKey(L"error") ? result.GetNamedString(L"error") : result.GetNamedString(L"message"));
        } catch (...) {
            refreshLocalNotificationSettings();
            setLocalNotificationStatus(trH(StringId::SettingsConfirmFailed));
        }
        if (cabinet_) cabinet_->webView().refreshNativeSettings();
    }

    ComboBox automaticPreferencePicker(std::wstring title,
        std::optional<graf::windows::VerifiedTargetIdentity> target) {
        ComboBox picker;
        picker.Header(box_value(title));
        picker.PlaceholderText(trH(StringId::SettingsPickerMixedPlaceholder));
        picker.HorizontalAlignment(HorizontalAlignment::Stretch);
        setAccessible(picker, AppStrings::Format(StringId::SettingsAutoRecordPickerA11y, {title}));
        for (auto preference : {graf::windows::AutomaticRecordingPreference::always,
                                graf::windows::AutomaticRecordingPreference::ask,
                                graf::windows::AutomaticRecordingPreference::never}) {
            picker.Items().Append(box_value(winrt::to_hstring(graf::windows::automaticRecordingPreferenceLabel(preference))));
        }
        picker.SelectionChanged([this, target](auto const& sender, auto const&) {
            if (updatingAutomaticPreferences_) return;
            if (capture_ && capture_->updateAdmissionBlocked()) {
                automaticPreferenceError_ = true;
                refreshAutomaticSettings();
                return;
            }
            const CustodyMutationScope mutation(shellMutations_);
            const auto selected = sender.template as<ComboBox>().SelectedIndex();
            if (selected < 0 || selected > 2) return;
            const auto preference = selected == 0 ? graf::windows::AutomaticRecordingPreference::always :
                selected == 1 ? graf::windows::AutomaticRecordingPreference::ask : graf::windows::AutomaticRecordingPreference::never;
            const auto saved = target ? automaticPolicy_.setPreference(*target, preference) :
                automaticPolicy_.setAllPreferences(preference);
            automaticPreferenceError_ = !saved;
            refreshAutomaticSettings();
        });
        return picker;
    }

    // The cabinet's recording settings page asks this app what it stores, and
    // saves through it. One store, two surfaces: the native menu and the cabinet
    // page stay in sync for auto-record rules, microphone, and local copies.
    std::string recordingSettingsAnswer() const {
        const auto settings = automaticPolicy_.settings();
        std::vector<graf::windows::NativeSettingsBridge::Target> targets;
        targets.reserve(settings.applications.size());
        for (const auto& application : settings.applications) {
            targets.push_back({
                application.target.targetKey,
                application.target.displayName,
                std::string(graf::windows::automaticRecordingPreferenceToken(application.preference))});
        }
        std::optional<graf::windows::NativeSettingsBridge::MicrophoneSnapshot> microphone;
        std::optional<graf::windows::NativeSettingsBridge::LocalCacheSnapshot> localCache;
        if (capture_) {
            graf::windows::NativeSettingsBridge::MicrophoneSnapshot mic;
            mic.selectedId = capture_->selectedMicrophone();
            mic.defaultLabel = trUtf8(StringId::InspectorMicDefaultWindows);
            bool selectedFound = mic.selectedId.empty();
            for (const auto& input : capture_->microphones()) {
                mic.inputs.push_back({input.stableId, input.friendlyName});
                if (input.stableId == mic.selectedId) selectedFound = true;
            }
            const auto statusWide = microphoneSettingError_.empty() ? capture_->sourceSummary() : microphoneSettingError_;
            mic.status = winrt::to_string(winrt::hstring(statusWide));
            const bool activeCapture = capture_->indicator().visible;
            std::string note;
            if (activeCapture) {
                note = trUtf8(StringId::SettingsMicLockedWhileRecording);
            }
            if (!selectedFound) {
                if (!note.empty()) note += " ";
                note += trUtf8(StringId::SettingsMicUnavailableNote);
            }
            mic.note = std::move(note);
            mic.disabled = activeCapture;
            microphone = std::move(mic);

            graf::windows::NativeSettingsBridge::LocalCacheSnapshot cache;
            cache.summary = winrt::to_string(winrt::hstring(capture_->custodySummary()));
            cache.warning = winrt::to_string(winrt::hstring(capture_->storageWarningText()));
            cache.canOpenManager = false;
            localCache = std::move(cache);
        }
        return graf::windows::NativeSettingsBridge::settingsReply(targets, microphone, localCache);
    }

    std::string answerNativeSettings(const graf::windows::WebView2Host::NativeSettingsRequest& request) {
        using graf::windows::NativeSettingsBridge::Action;
        if (capture_ && capture_->updateAdmissionBlocked()) {
            if (request.handler == graf::windows::NativeSettingsBridge::kNotificationSettingsHandler)
                return graf::windows::NativeSettingsBridge::notificationSettingsReply({}, false, {},
                    AppStrings::TextUtf8(StringId::SettingsUnavailableUpdating));
            return graf::windows::NativeSettingsBridge::failureReply(
                AppStrings::TextUtf8(StringId::SettingsUnavailableUpdating));
        }
        const CustodyMutationScope mutation(shellMutations_);
        if (request.handler == graf::windows::NativeSettingsBridge::kNotificationSettingsHandler) {
            if (!reminders_ || !request.notification)
                return graf::windows::NativeSettingsBridge::notificationSettingsReply({}, false, {},
                    AppStrings::TextUtf8(StringId::SettingsNotificationRequestUnsupported));
            bindNotificationContext();
            const std::string zone = cabinet_ ? cabinet_->webView().preferredUserTimeZone() : std::string{};
            const auto reply = reminders_->settings(*request.notification, reminderWallTime(), std::chrono::steady_clock::now(),
                capture_->indicator().visible, zone);
            refreshLocalNotificationSettings();
            return reply;
        }
        if (request.handler != graf::windows::NativeSettingsBridge::kRecordingSettingsHandler) {
            return graf::windows::NativeSettingsBridge::failureReply(AppStrings::TextUtf8(StringId::SettingsUnknownPage));
        }
        const auto action = graf::windows::NativeSettingsBridge::actionFromToken(request.action);
        if (!action) return graf::windows::NativeSettingsBridge::failureReply(AppStrings::TextUtf8(StringId::SettingsUnknownAction));
        if (*action == Action::read) return recordingSettingsAnswer();
        if (*action == Action::openLocalCache) {
            return recordingSettingsAnswer();
        }
        if (*action == Action::setMicrophone) {
            if (!capture_) {
                return graf::windows::NativeSettingsBridge::failureReply(AppStrings::TextUtf8(StringId::SettingsMicUnavailable));
            }
            if (capture_->indicator().visible) {
                return graf::windows::NativeSettingsBridge::failureReply(AppStrings::TextUtf8(StringId::SettingsMicLockedWhileRecording));
            }
            if (!request.microphoneId.empty()) {
                const auto& inputs = capture_->microphones();
                const bool exists = std::any_of(inputs.begin(), inputs.end(), [&](const auto& input) {
                    return input.stableId == request.microphoneId;
                });
                if (!exists) {
                    return graf::windows::NativeSettingsBridge::failureReply(AppStrings::TextUtf8(StringId::SettingsMicDeviceMissing));
                }
            }
            if (!capture_->selectMicrophone(request.microphoneId)) {
                return graf::windows::NativeSettingsBridge::failureReply(AppStrings::TextUtf8(StringId::SettingsMicSaveFailed));
            }
            microphoneSettingError_.clear();
            microphoneChoicesKey_.clear();
            updateMicrophoneChoices(false);
            return recordingSettingsAnswer();
        }
        const auto preference = graf::windows::automaticRecordingPreferenceFromToken(request.rule);
        if (!preference) {
            return graf::windows::NativeSettingsBridge::failureReply(AppStrings::TextUtf8(StringId::SettingsUnknownAutoRule));
        }
        bool saved = false;
        if (*action == Action::setAll) {
            saved = automaticPolicy_.setAllPreferences(*preference);
        } else {
            const auto target = verifiedTarget(request.targetId);
            if (!target) return graf::windows::NativeSettingsBridge::failureReply(AppStrings::TextUtf8(StringId::SettingsAppNotInCatalog));
            saved = automaticPolicy_.setPreference(*target, *preference);
        }
        if (!saved) {
            return graf::windows::NativeSettingsBridge::failureReply(
                AppStrings::TextUtf8(StringId::SettingsAutoSaveFailed));
        }
        automaticPreferenceError_ = false;
        // The native page shows the same store, so it is brought to the state that
        // was just saved; the cabinet page is answered with that same state.
        refreshAutomaticSettings();
        return recordingSettingsAnswer();
    }

    std::optional<graf::windows::VerifiedTargetIdentity> verifiedTarget(std::string_view targetKey) const {
        return verifiedTargets_.catalogIdentityForKey(targetKey);
    }

    void cancelAgentConnectorWork(bool joinThread) noexcept {
        if (agentConnectors_) agentConnectors_->cancelActive();
        if (joinThread && agentConnectorThread_.joinable()) {
            try { agentConnectorThread_.join(); } catch (...) {}
        }
    }

    void handleAgentConnectorRequest(
        const graf::windows::NativeSettingsBridge::AgentConnectorRequest& request,
        graf::windows::WebView2Host::AgentConnectorsReply reply) {
        using graf::windows::NativeSettingsBridge::AgentConnectorAction;
        if (!agentConnectors_) {
            reply(graf::windows::NativeSettingsBridge::agentConnectorsActionReply(
                "error", AppStrings::TextUtf8(StringId::AgentConnectorsUnavailable)));
            return;
        }
        if (request.action == AgentConnectorAction::cancel) {
            agentConnectors_->cancelActive();
            reply(graf::windows::NativeSettingsBridge::agentConnectorsActionReply(
                "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled)));
            return;
        }
        if (request.action == AgentConnectorAction::detect) {
            try {
                reply(agentConnectors_->handle(request));
            } catch (...) {
                reply(graf::windows::NativeSettingsBridge::agentConnectorsActionReply(
                    "error", AppStrings::TextUtf8(StringId::AgentDetectFailed)));
            }
            return;
        }
        if (agentConnectorBusy_->load()) {
            reply(graf::windows::NativeSettingsBridge::agentConnectorsActionReply(
                "error", AppStrings::TextUtf8(StringId::AgentAnotherConnectionWait)));
            return;
        }
        if (agentConnectorThread_.joinable()) {
            agentConnectorThread_.join();
        }
        agentConnectorBusy_->store(true);
        auto service = agentConnectors_;
        auto busy = agentConnectorBusy_;
        agentConnectorThread_ = std::thread([service, busy, request, reply = std::move(reply)]() mutable {
            std::string body;
            try {
                body = service->handle(request);
            } catch (...) {
                body = graf::windows::NativeSettingsBridge::agentConnectorsActionReply(
                    "error", AppStrings::TextUtf8(StringId::NativeSettingsActionFailed));
            }
            // Clear busy BEFORE posting the reply so an immediate follow-up request from JS never races.
            busy->store(false);
            reply(std::move(body));
        });
    }

    void refreshAutomaticSettings() {
        if (!bulkAutomaticPreference_) return;
        const auto settings = automaticPolicy_.settings();
        updatingAutomaticPreferences_ = true;
        const auto index = [](graf::windows::AutomaticRecordingPreference value) {
            return value == graf::windows::AutomaticRecordingPreference::always ? 0 :
                value == graf::windows::AutomaticRecordingPreference::ask ? 1 : 2;
        };
        bulkAutomaticPreference_.IsEnabled(!settings.applications.empty());
        bulkAutomaticPreference_.SelectedIndex(settings.bulkPreference ? index(*settings.bulkPreference) : -1);
        for (const auto& [target, picker] : automaticPreferencePickers_)
            picker.SelectedIndex(index(automaticPolicy_.preference(target)));
        updatingAutomaticPreferences_ = false;
        if (cabinet_) cabinet_->webView().refreshNativeSettings();
        const auto failed = automaticPreferenceError_ || settings.preferenceWriteFailed;
        automaticSettingsError_.Text(failed ? trH(StringId::SettingsAutoSaveFailed) : hstring(L""));
        automaticSettingsError_.Visibility(failed ? Visibility::Visible : Visibility::Collapsed);
    }

    [[nodiscard]] graf::windows::InteractionPermit interactionPermit() const noexcept {
        return !shuttingDown_ && tray_ ? tray_->interactionPermit() : graf::windows::InteractionPermit{};
    }

    void invalidateNotificationInteraction() {
        if (shuttingDown_ || !capture_) return;
        cancelCalendarJoin();
        pendingProblems_.clear();
        presentedProblem_.reset();
        // Revoke proposals and pending starts, but keep tracking an accepted
        // automatic recording. Its indicator and Stop are independent surfaces.
        if (!capture_->indicator().visible || capture_->indicator().state == graf::windows::SessionState::starting)
            automaticPolicy_.cancel();
        capture_->notificationCard().invalidatePresentation();
        (void)closeAutomaticPrompt(automaticPromptGeneration_);
        detectionSnapshot_ = {};
        detectionNotBefore_ = graf::windows::DetectionClock::now();
        if (reminderCancellation_) reminderCancellation_->store(true);
        reminderRequestIdentity_ = {};
        pendingReminderAction_.reset();
        reminderFlightAction_.reset();
        if (reminders_) reminders_->calendarFailed(false, reminderWallTime()); // not an account/history reset
        lastReminderRequest_ = 0;
    }

    void refreshNotificationInteraction() {
        const auto permit = interactionPermit();
        if (permit.epoch != notificationInteractionEpoch_ || (!permit.allowed && notificationInteractionAllowed_))
            invalidateNotificationInteraction();
        notificationInteractionEpoch_ = permit.epoch;
        notificationInteractionAllowed_ = permit.allowed;
    }

    graf::windows::AutomaticRecordingPrerequisites automaticPrerequisites() const {
        graf::windows::AutomaticRecordingPrerequisites result;
        result.capture = capture_->readiness();
        result.recordingAlreadyActive = capture_->indicator().visible;
        // Only this decision's own starting lease is exempt. A manual start or
        // a different session remains an active-recording blocker.
        if (capture_->indicator().state == graf::windows::SessionState::starting &&
            automaticPolicy_.hasPendingStart(capture_->sessionId())) result.recordingAlreadyActive = false;
        result.visibleIndicatorAvailable = indicatorWindow_ && indicatorText_;
        // A previous finalization can leave the prepared button disabled.
        // Admission checks the surface and native action; ensure restores it before Start.
        result.oneActionStopAvailable = result.visibleIndicatorAvailable && indicatorStop_ &&
            indicatorStop_.Visibility() == Visibility::Visible &&
            (!capture_->indicator().visible || capture_->indicator().stopAvailable);
        result.suppressed = shuttingDown_ || exitRequested_ || capture_->updateAdmissionBlocked() ||
            permissionDialogOpen_->load() || localActionDialogOpen_->load() || quitDialogOpen_->load() ||
            !interactionPermit().allowed;
        return result;
    }

    void consumeDetectionSnapshot() {
        if (detectionFuture_.valid() && detectionFuture_.wait_for(std::chrono::seconds(0)) == std::future_status::ready) {
            try {
                auto snapshot = detectionFuture_.get();
                for (const auto& sig : snapshot.unknownPublisherSignals) {
                    telemetrySync_.recordWindowsPublisher(sig, meetingTelemetryUploadAllowed_);
                }
                for (const auto& dom : snapshot.unknownBrowserDomainSignals) {
                    telemetrySync_.recordBrowserDomain(dom, meetingTelemetryUploadAllowed_);
                }
                detectionSnapshot_ = snapshot.observedAt >= detectionNotBefore_ ? std::move(snapshot) :
                    graf::windows::TargetDetectionSnapshot{};
            }
            catch (...) { detectionSnapshot_ = {}; }
        }
    }

    void provisionBrowserBridgeIfNeeded(bool force = false) {
        if (browserBridgeProvisioned_ && !force) return;
        browserBridgeProvisioned_ = true;
        (void)browserBridgeServer_.start();
        wchar_t exeBuf[MAX_PATH]{};
        std::string bundledHelper;
        const DWORD exeLen = GetModuleFileNameW(nullptr, exeBuf, MAX_PATH);
        if (exeLen > 0) {
            std::filesystem::path exePath(std::wstring(exeBuf, exeLen));
            bundledHelper = (exePath.parent_path() / L"graf-browser-bridge-host.exe").u8string();
        }
        std::string appVersion = "dev";
        try {
            const auto v = winrt::Windows::ApplicationModel::Package::Current().Id().Version();
            appVersion = std::to_string(v.Major) + "." + std::to_string(v.Minor) + "." +
                std::to_string(v.Build) + "." + std::to_string(v.Revision);
        } catch (...) {
            // Unpackaged development run has no MSIX identity.
        }
        browserBridgeStatus_ = browserBridgeInstaller_.provisionIfNeeded(
            bundledHelper,
            appVersion,
            force,
            graf::windows::WindowsBrowserExtensionBridgeInstaller::extraChromiumIdsFromEnvironment()
        );
        if (browserBridgeStatusText_) {
            browserBridgeStatusText_.Text(winrt::to_hstring(browserBridgeStatus_.summaryUtf8()));
        }
    }

    void refreshMeetingTargetRegistry(bool wakeOrActivate) {
        if (!capture_ || shuttingDown_ || exitRequested_ || capture_->updateAdmissionBlocked()) return;
        provisionBrowserBridgeIfNeeded(false);
        (void)browserBridgeServer_.currentEvents();
        const auto now = std::chrono::steady_clock::now();
        if (!registryCacheLoaded_) {
            registryCacheLoaded_ = true;
            const auto cachePath = graf::windows::MeetingTargetRegistrySync::defaultCachePath();
            if (auto cached = graf::windows::MeetingTargetRegistrySync::loadCache(cachePath)) {
                (void)graf::windows::MeetingTargetRegistrySync::decodeAndApply(
                    cached->body, cached->etag, verifiedTargets_);
            }
        }
        const auto account = capture_->currentAccount();
        const auto generation = capture_->authGeneration();
        if (!account) {
            registrySyncScheduler_.resetForAuthChange();
            telemetrySync_.resetForAuthChange();
            registryAuthGeneration_.reset();
            registryFutureGeneration_.reset();
            telemetryFutureGeneration_.reset();
            return;
        }
        if (registryAuthGeneration_ != generation) {
            registryAuthGeneration_ = generation;
            registryFutureGeneration_.reset();
            telemetryFutureGeneration_.reset();
            registrySyncScheduler_.resetForAuthChange();
            telemetrySync_.resetForAuthChange();
        }
        if (registryFuture_.valid() && registryFuture_.wait_for(std::chrono::seconds(0)) == std::future_status::ready) {
            const auto futureGeneration = registryFutureGeneration_;
            registryFutureGeneration_.reset();
            try {
                const auto response = registryFuture_.get();
                if (futureGeneration == generation) {
                    if (response.notModified || response.status == 304) {
                        registrySyncScheduler_.markSuccess(now);
                    } else if (response.status == 200 && !response.body.empty()) {
                        if (graf::windows::MeetingTargetRegistrySync::decodeAndApply(
                                response.body, response.etag, verifiedTargets_)) {
                            (void)graf::windows::MeetingTargetRegistrySync::saveCache(
                                graf::windows::MeetingTargetRegistrySync::defaultCachePath(),
                                response.etag, response.body);
                            registrySyncScheduler_.markSuccess(now);
                        } else {
                            registrySyncScheduler_.markFailure(now, 422);
                        }
                    } else {
                        registrySyncScheduler_.markFailure(now, response.status);
                    }
                }
            } catch (...) {
                if (futureGeneration == generation) {
                    registrySyncScheduler_.markFailure(now, 0);
                }
            }
        }
        if (!registryFuture_.valid() && registrySyncScheduler_.shouldFetch(now, wakeOrActivate)) {
            registrySyncScheduler_.markInFlight(now);
            graf::windows::DesktopHttpConfig config;
            config.sessionToken = capture_->authSessionToken();
            config.workspaceId = account->workspaceId;
            const std::string etag = verifiedTargets_.catalogEtag();
            std::packaged_task<graf::windows::RegistryFetchResponse()> task(
                [config = std::move(config), etag] {
                    return graf::windows::MeetingTargetRegistrySync::fetchRemote(config, etag);
                });
            try {
                auto future = task.get_future();
                std::thread(std::move(task)).detach();
                registryFuture_ = std::move(future);
                registryFutureGeneration_ = generation;
            } catch (...) {
                registryFutureGeneration_.reset();
                registrySyncScheduler_.markFailure(now, 0);
            }
        }
    }

    void refreshMeetingDetectionTelemetryUpload() {
        if (!capture_ || shuttingDown_ || exitRequested_ || capture_->updateAdmissionBlocked()) return;
        const auto generation = capture_->authGeneration();
        const auto now = std::chrono::steady_clock::now();
        if (telemetryFuture_.valid() && telemetryFuture_.wait_for(std::chrono::seconds(0)) == std::future_status::ready) {
            const auto futureGeneration = telemetryFutureGeneration_;
            telemetryFutureGeneration_.reset();
            try {
                const auto response = telemetryFuture_.get();
                if (futureGeneration == generation) {
                    telemetrySync_.markResult(response.status, now);
                }
            } catch (...) {
                if (futureGeneration == generation) {
                    telemetrySync_.markResult(0, now);
                }
            }
        }
        const auto account = capture_->currentAccount();
        if (!account || telemetryFuture_.valid() || !telemetrySync_.shouldUpload(now, meetingTelemetryUploadAllowed_)) {
            return;
        }
        telemetrySync_.markInFlight();
        const auto sysNow = std::chrono::system_clock::now();
        const auto nowMs = static_cast<std::uint64_t>(
            std::chrono::duration_cast<std::chrono::milliseconds>(sysNow.time_since_epoch()).count());
        const auto dayStartMs = (nowMs / 86'400'000ULL) * 86'400'000ULL;
        const std::string startIso = graf::windows::DesktopApiClient::formatUtcInstant(dayStartMs);
        const std::string endIso = graf::windows::DesktopApiClient::formatUtcInstant(nowMs);
        const std::string dayKey = startIso.size() >= 10 ? startIso.substr(0, 10) : std::string{"today"};
        std::string body = telemetrySync_.buildPayloadJson(
            "windows", "11", verifiedTargets_.catalogVersion(), startIso, endIso);
        std::string idem = graf::windows::MeetingDetectionTelemetrySync::buildIdempotencyKey(dayKey, body);
        graf::windows::DesktopHttpConfig config;
        config.sessionToken = capture_->authSessionToken();
        config.workspaceId = account->workspaceId;
        std::packaged_task<graf::windows::TelemetryUploadResponse()> task(
            [config = std::move(config), idem = std::move(idem), body = std::move(body)] {
                return graf::windows::MeetingDetectionTelemetrySync::postTelemetry(config, idem, body);
            });
        try {
            auto future = task.get_future();
            std::thread(std::move(task)).detach();
            telemetryFuture_ = std::move(future);
            telemetryFutureGeneration_ = generation;
        } catch (...) {
            telemetryFutureGeneration_.reset();
            telemetrySync_.markResult(0, now);
        }
    }

    void refreshAutomaticRecording() {
        consumeDetectionSnapshot();
        const auto now = graf::windows::DetectionClock::now();
        if (automaticPolicy_.shouldStopCapture(detectionSnapshot_, capture_->indicator().visible, now))
            (void)capture_->stop();
        if (!detectionFuture_.valid() && now - lastDetectionRequest_ >= std::chrono::seconds(1)) {
            lastDetectionRequest_ = now;
            // The worker owns an immutable registry copy; no UI/queue reference
            // survives shutdown, and signature verification never blocks Stop.
            std::packaged_task<graf::windows::TargetDetectionSnapshot()> task([registry = verifiedTargets_] {
                return graf::windows::WindowsTargetDetector::snapshot(registry);
            });
            try {
                auto future = task.get_future();
                std::thread(std::move(task)).detach();
                detectionFuture_ = std::move(future);
            } catch (...) { detectionSnapshot_ = {}; }
        }
        const auto decision = automaticPolicy_.update(detectionSnapshot_, automaticPrerequisites(), now);
        if (decision.shouldStart) startAutomaticRecording(decision);
        switch (detectionSnapshot_.status) {
        case graf::windows::TargetDetectionStatus::noVerifiedTargets:
            autoRecordDetail_.Text(trH(StringId::AutoRecordNoRegistry));
            break;
        case graf::windows::TargetDetectionStatus::ready:
            autoRecordDetail_.Text(trH(automaticPolicy_.state() == graf::windows::AutomaticPromptState::countdown
                ? StringId::AutoRecordMeetingDetected
                : capture_->indicator().visible ? StringId::AutoRecordActiveHint
                : automaticPrerequisites().allowsStart() ? StringId::AutoRecordWaiting
                : StringId::AutoRecordPausedReadiness));
            break;
        default:
            autoRecordDetail_.Text(trH(StringId::AutoRecordDetectionFailed));
            break;
        }
        if (automaticPreferenceError_) autoRecordDetail_.Text(
            std::wstring(autoRecordDetail_.Text().c_str()) + tr(StringId::AutoRecordSaveErrorSuffix));
        updateAutomaticPrompt();
    }

    void startAutomaticRecording(const graf::windows::AutomaticRecordingDecision& decision) {
        if (!decision.shouldStart || !automaticPolicy_.canBindStart(decision.generation)) return;
        const auto permit = interactionPermit();
        if (!permit.allowed || !automaticPrerequisites().allowsStart() || !ensureRecordingIndicator()) {
            automaticPolicy_.cancel();
            return;
        }
        const auto result = capture_->record([this, generation = decision.generation, interactionEpoch = permit.epoch](const std::string& sessionId) {
            const bool bound = automaticPolicy_.bindStart(generation, sessionId);
            return [this, generation, bound, interactionEpoch](std::string_view currentSession) {
                if (!bound) return false;
                // pollHealth also runs from pause/resume and before the ordinary
                // detection tick. Consume any completed observation here, without
                // waiting, pumping UI events or reentering capture polling.
                consumeDetectionSnapshot();
                capture_->refreshPermission();
                auto prerequisites = automaticPrerequisites();
                prerequisites.visibleIndicatorAvailable = recordingIndicatorAvailable();
                prerequisites.oneActionStopAvailable = prerequisites.visibleIndicatorAvailable;
                // Prerequisite queries can outlive the interaction epoch. This
                // final fresh permit must be the last query before acceptance.
                const auto permit = interactionPermit();
                if (!permit.allowed || permit.epoch != interactionEpoch) return false;
                return automaticPolicy_.acceptStart(generation, currentSession, detectionSnapshot_, prerequisites);
            };
        });
        if (result.accepted() && (result.state == graf::windows::SessionState::starting ||
                                  result.state == graf::windows::SessionState::recording)) {
            recordingStartedAt_ = 0;
        } else {
            automaticPolicy_.cancel();
        }
    }

    bool closeAutomaticPrompt(std::uint64_t generation) noexcept {
        if (generation != automaticPromptGeneration_) return true;
        const auto id = std::exchange(automaticPromptId_, std::string{});
        automaticPromptTargetKey_.clear();
        rememberAutomaticChoice_ = false;
        if (capture_ && capture_->notificationCard().visible() &&
            capture_->notificationCard().kind() == graf::windows::NoticeKind::recordingPrompt &&
            capture_->notificationCard().id() == id) capture_->notificationCard().dismiss();
        return true;
    }

    void updateAutomaticPrompt() {
        using namespace graf::windows;
        const auto view = AutomaticRecordingPrompt::view(automaticPolicy_);
        const auto key = VerifiedTargetRegistry::identityKey(automaticPolicy_.target());
        if (!automaticPromptId_.empty() && automaticPromptTargetKey_ != key)
            (void)closeAutomaticPrompt(automaticPromptGeneration_);
        if (!view.visible) { (void)closeAutomaticPrompt(automaticPromptGeneration_); return; }
        if (automaticPromptId_.empty()) {
            ++automaticPromptGeneration_;
            automaticPromptId_ = "prompt:" + std::to_string(automaticPromptGeneration_);
            automaticPromptTargetKey_ = key;
            rememberAutomaticChoice_ = false;
        }
        const auto generation = automaticPromptGeneration_;
        const auto current = [this, generation, key] {
            return !shuttingDown_ && capture_ && !capture_->updateAdmissionBlocked() &&
                !automaticPromptId_.empty() && generation == automaticPromptGeneration_ &&
                automaticPolicy_.state() == AutomaticPromptState::countdown &&
                VerifiedTargetRegistry::identityKey(automaticPolicy_.target()) == key;
        };
        NoticeContent content{NoticeKind::recordingPrompt, automaticPromptId_,
            std::wstring(winrt::to_hstring(view.title).c_str()),
            deviceDisplayName(view.applicationName) + L". " +
                std::wstring(winrt::to_hstring(view.accessibleDescription).c_str()),
            {{std::wstring(winrt::to_hstring(view.secondaryAction).c_str()), NoticeAction::skip},
             {std::wstring(winrt::to_hstring(view.primaryAction).c_str()), NoticeAction::record}}};
        content.checkboxTitle = std::wstring(winrt::to_hstring(view.rememberChoiceLabel).c_str());
        content.rememberChoice = rememberAutomaticChoice_;
        NoticePresentationHooks hooks;
        hooks.beforeFirstShow = [this, current] {
            capture_->refreshPermission();
            return current() && automaticPrerequisites().allowsStart();
        };
        hooks.onPresented = [this, current] {
            if (current() && !automaticPolicy_.confirmPromptPresented(
                capture_->notificationCard().deadline() - std::chrono::seconds(8))) automaticPolicy_.cancel();
        };
        hooks.onRememberChanged = [this, current](bool value) { if (current()) rememberAutomaticChoice_ = value; };
        hooks.onInvalidated = [this, generation, current] {
            if (current()) automaticPolicy_.cancel();
            (void)closeAutomaticPrompt(generation);
        };
        hooks.onExpired = [this, generation, current] {
            if (current()) {
                consumeDetectionSnapshot();
                const auto decision = automaticPolicy_.update(detectionSnapshot_, automaticPrerequisites());
                if (decision.shouldStart) startAutomaticRecording(decision);
                else automaticPolicy_.cancel();
            }
            (void)closeAutomaticPrompt(generation);
        };
        const auto now = std::chrono::steady_clock::now();
        const bool shown = capture_->notificationCard().present(std::move(content), now, now + std::chrono::seconds(8),
            [this, generation, current](NoticeAction action) {
                if (!current()) return;
                const CustodyMutationScope mutation(shellMutations_);
                consumeDetectionSnapshot();
                AutomaticRecordingDecision decision;
                if (action == NoticeAction::record)
                    decision = automaticPolicy_.recordNow(rememberAutomaticChoice_, detectionSnapshot_, automaticPrerequisites());
                else if (action == NoticeAction::skip) decision = automaticPolicy_.refuse(rememberAutomaticChoice_);
                else return;
                automaticPreferenceError_ = automaticPolicy_.settings().preferenceWriteFailed;
                (void)closeAutomaticPrompt(generation);
                startAutomaticRecording(decision);
                refreshAutomaticSettings();
                refreshNativeState();
            },
            [this, generation, current] {
                if (current()) automaticPolicy_.cancel();
                (void)closeAutomaticPrompt(generation);
            }, std::move(hooks));
        if (!shown) {
            if (current()) {
                automaticPolicy_.cancel();
                localActionNotice_ = tr(StringId::AutoPromptShowFailed);
            }
            (void)closeAutomaticPrompt(generation);
        }
    }

    void syncUpdateAdmission() noexcept {
        if (capture_) capture_->setUpdateAdmissionBlocked(appUpdate_.blocksNewWork());
        if (appUpdate_.blocksNewWork()) { try { cancelLocalAudioExport(); } catch (...) {} }
    }

    [[nodiscard]] bool readyForUpdate() const noexcept {
        return capture_ && !shuttingDown_ && !exitRequested_ && capture_->localQueueComplete() &&
            capture_->updateWorkDrained() && deletionSelectionsInFlight_ == 0 &&
            shellMutations_ == 0 && !calendarJoin_.busy() && !calendarCalling_;
    }

    void refreshUpdateWindow() {
        appUpdate_.tick(graf::windows::WindowsAppUpdateController::Clock::now(), readyForUpdate(),
            [this] { return readyForUpdate(); });
        syncUpdateAdmission();
        const bool available = appUpdate_.available();
        if (available != updateBadgeVisible_) {
            updateBadgeVisible_ = available;
            if (cabinet_) cabinet_->webView().setAppUpdateAvailable(available);
        }
        if (!updateWindow_) return;
        const auto detail = graf::windows::appUpdateDetail(appUpdate_.result(), appUpdate_.busy());
        if (updateDetail_.Text() != detail) {
            updateDetail_.Text(detail);
            setAccessible(updateDetail_, detail);
            try {
                using namespace winrt::Microsoft::UI::Xaml::Automation::Peers;
                if (const auto peer = FrameworkElementAutomationPeer::FromElement(updateDetail_))
                    peer.RaiseAutomationEvent(AutomationEvents::LiveRegionChanged);
            } catch (...) {}
        }
        updateCheckButton_.IsEnabled(!appUpdate_.busy() && !exitRequested_);
        updateInstallButton_.IsEnabled(appUpdate_.canInstall() && capture_ &&
            !graf::windows::isCaptureState(capture_->indicator().state) &&
            capture_->localQueueComplete() && !exitRequested_);
        updateInstallButton_.Visibility(appUpdate_.canInstall() ? Visibility::Visible : Visibility::Collapsed);
        if (updateStoreButton_) {
            updateStoreButton_.Visibility(appUpdate_.storeManaged() ? Visibility::Visible : Visibility::Collapsed);
        }
        updateCancelButton_.Visibility(appUpdate_.blocksNewWork() ? Visibility::Visible : Visibility::Collapsed);
    }

    void openUpdateWindow() {
        if (shuttingDown_ || exitRequested_) return;
        if (updateWindow_) { updateWindow_.Activate(); return; }
        updateWindow_ = Window();
        updateWindow_.Title(trH(StringId::UpdateWindowTitle));
        applyWindowIcon(updateWindow_);
        auto views = buildUpdateWindowViews(shellIsDark_);
        updateContent_ = views.content;
        updateTitle_ = views.title;
        updateDetail_ = views.detail;
        updateCheckButton_ = views.checkButton;
        updateInstallButton_ = views.installButton;
        updateStoreButton_ = views.storeButton;
        updateCancelButton_ = views.cancelButton;
        updateCloseButton_ = views.closeButton;
        updateStoreButton_.Click([](auto const&, auto const&) {
            ShellExecuteW(
                nullptr,
                L"open",
                winrt::to_hstring(std::string(graf::windows::WindowsOnboardingState::kMicrosoftStoreProductUri)).c_str(),
                nullptr,
                nullptr,
                SW_SHOWNORMAL);
        });
        updateCheckButton_.Click([this](auto const&, auto const&) {
            if (shuttingDown_ || exitRequested_) return;
            (void)appUpdate_.check(graf::windows::WindowsAppUpdateController::Clock::now());
            refreshUpdateWindow();
        });
        updateInstallButton_.Click([this](auto const&, auto const&) {
            if (shuttingDown_ || exitRequested_ || !capture_ || !appUpdate_.canInstall()) return;
            // Close admission before native source checks can enter COM and
            // dispatch a queued Record/delete action on this STA.
            capture_->setUpdateAdmissionBlocked(true);
            const bool preparing = appUpdate_.beginInstall(graf::windows::WindowsAppUpdateController::Clock::now(),
                graf::windows::isCaptureState(capture_->indicator().state), capture_->localQueueComplete());
            syncUpdateAdmission();
            if (preparing) {
                automaticPolicy_.cancel();
                (void)closeAutomaticPrompt(automaticPromptGeneration_);
            }
            refreshUpdateWindow();
        });
        updateCancelButton_.Click([this](auto const&, auto const&) {
            appUpdate_.close();
            syncUpdateAdmission();
            refreshUpdateWindow();
        });
        views.closeButton.Click([this](auto const&, auto const&) { if (updateWindow_) updateWindow_.Close(); });
        auto scroll = ScrollViewer();
        scroll.Background(themeBrush(L"ApplicationPageBackgroundThemeBrush"));
        scroll.Content(updateContent_);
        updateWindow_.Content(scroll);
        updateWindow_.Closed([this](auto const&, auto const&) {
            appUpdate_.close();
            syncUpdateAdmission();
            updateWindow_ = nullptr;
            updateContent_ = nullptr;
            updateTitle_ = nullptr;
            updateDetail_ = nullptr;
            updateCheckButton_ = nullptr;
            updateInstallButton_ = nullptr;
            updateStoreButton_ = nullptr;
            updateCancelButton_ = nullptr;
            updateCloseButton_ = nullptr;
        });
        const auto window = updateWindow_;
        (void)appUpdate_.check(graf::windows::WindowsAppUpdateController::Clock::now());
        refreshUpdateWindow();
        if (shuttingDown_ || exitRequested_ || window != updateWindow_) return;
        window.Activate();
        if (shuttingDown_ || exitRequested_ || window != updateWindow_) return;
        applyWindowChrome(nativeWindowHandle(window), shellIsDark_);
        resizeWindowLogical(window, 560, 380, true);
    }

    void showPermissionOnboarding() {
        openOnboardingWizard(graf::windows::WindowsOnboardingStep::sound);
    }

    bool canStartRecording() const {
        return !shuttingDown_ && !exitRequested_ && capture_ &&
            !capture_->updateAdmissionBlocked() &&
            !graf::windows::isCaptureState(capture_->indicator().state) && capture_->recordingReady();
    }

    void recordCapture(const std::function<bool()>& current = {}) {
        if (shuttingDown_ || exitRequested_ || !capture_ || capture_->updateAdmissionBlocked() ||
            graf::windows::isCaptureState(capture_->indicator().state) || (current && !current())) return;
        if (!capture_->localQueueComplete()) {
            localActionNotice_ = capture_->custodySummary();
            return;
        }
        // A tray command can outlive its menu snapshot. Use the same fresh
        // permission/device/storage gate as the shell, not the painted flags.
        capture_->refreshReadiness();
        if (!capture_->microphonePermissionGranted() && !capture_->allowSystemAudioOnly()) {
            openMainWindow();
            openOnboardingWizard(graf::windows::WindowsOnboardingStep::sound);
            refreshNativeState();
            return;
        }
        if ((current && !current()) || !canStartRecording() || !ensureRecordingIndicator()) { refreshNativeState(); return; }
        if (!canStartRecording() || (current && !current())) return;
        localActionNotice_.clear();
        automaticPolicy_.cancel();
        recordingStartedAt_ = 0;
        const auto started = capture_->record();
        if (started.accepted() && !onboardingFlags_.firstRecordingHintSeen) {
            onboardingFlags_.firstRecordingHintSeen = true;
            saveOnboardingFlags();
            localActionNotice_ = tr(StringId::FirstRecordingMuteHint);
        }
        refreshNativeState();
    }

    void stopCapture() {
        if (!capture_) return;
        automaticPolicy_.cancel();
        const auto result = capture_->stop();
        if (result.accepted() || !capture_->indicator().visible) {
            if (micHotkey_) micHotkey_->deactivate();
            if (floatingPill_) floatingPill_->hide();
            micMute_.endMonitoringAndRestore();
            pendingPrivacyPause_ = false;
            pendingPrivacyResume_ = false;
            activePillNotice_.reset();
        }
        refreshNativeState();
    }

    [[nodiscard]] bool shellExitJobsDrained() const noexcept {
        return deletionSelectionsInFlight_ == 0 && shellMutations_ == 0 &&
            !calendarResolverThread_.joinable() && !calendarCalling_ && !calendarJoin_.busy();
    }
    [[nodiscard]] bool exitWorkDrained() const noexcept {
        return exitRequested_ && shellExitJobsDrained() && !appUpdate_.blocksNewWork() &&
            (!capture_ || capture_->shutdownWorkDrained());
    }
    void beginExit() {
        flushMainWindowPlacement();
        exitRequested_ = true;
        cancelPendingSharedActivation(true);
        cancelLocalAudioExport();
        cancelCalendarJoin();
        resetSummarySync();
        automaticPolicy_.cancel();
        (void)closeAutomaticPrompt(automaticPromptGeneration_);
        stopOnboardingSoundTest();
        permissionCompanion_.close();
        appUpdate_.close();
        syncUpdateAdmission();
        if (micHotkey_) micHotkey_->deactivate();
        if (floatingPill_) floatingPill_->hide();
        micMute_.endMonitoringAndRestore();
        pendingPrivacyPause_ = false;
        pendingPrivacyResume_ = false;
        if (capture_) {
            capture_->requestShutdown(); // Stop/cancel now; already accepted deletion replies still drain.
            if (shellExitJobsDrained()) capture_->shutdown();
            publishCaptureState();
        }
    }
    void requestExit() {
        if (!window_ || shuttingDown_) return;
        beginExit();
        if (exitWorkDrained()) window_.Close();
    }
    void confirmQuitDuringRecording() {
        if (shuttingDown_ || exitRequested_) return;
        const auto state = capture_ ? capture_->indicator().state : graf::windows::SessionState::idle;
        const bool activeCapture = state == graf::windows::SessionState::starting ||
            state == graf::windows::SessionState::recording ||
            state == graf::windows::SessionState::paused ||
            state == graf::windows::SessionState::degraded;
        if (!activeCapture) {
            requestExit();
            return;
        }
        const auto alive = alive_;
        const auto quitDialogOpen = quitDialogOpen_;
        auto fallbackNativeConfirm = [this, alive, quitDialogOpen]() {
            if (!alive->load() || shuttingDown_ || exitRequested_ || quitDialogOpen->load()) return;
            quitDialogOpen->store(true);
            const std::wstring bodyText = tr(StringId::QuitRecordingBody);
            const std::wstring titleText = tr(StringId::QuitRecordingTitle);
            const bool confirmed = MessageBoxW(
                mainWindowHandle_,
                bodyText.c_str(),
                titleText.c_str(),
                MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2) == IDYES;
            quitDialogOpen->store(false);
            if (!alive->load()) return;
            if (!shuttingDown_ && !exitRequested_ && confirmed) requestExit();
        };
        if (quitDialogOpen->load()) return;
        openMainWindow();
        if (!root_ || !root_.XamlRoot() || permissionDialogOpen_->load() || localActionDialogOpen_->load() ||
            calendarDialogOpen()) {
            fallbackNativeConfirm();
            return;
        }
        quitDialogOpen->store(true);
        ContentDialog dialog;
        dialog.XamlRoot(root_.XamlRoot());
        dialog.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);
        dialog.Title(box_value(trH(StringId::QuitRecordingTitle)));
        dialog.Content(box_value(trH(StringId::QuitRecordingBody)));
        dialog.PrimaryButtonText(trH(StringId::QuitRecordingPrimary));
        dialog.CloseButtonText(trH(StringId::QuitRecordingContinue));
        dialog.DefaultButton(ContentDialogButton::Close);
        const auto dispatcher = root_.DispatcherQueue();
        try {
            dialog.ShowAsync().Completed([this, alive, quitDialogOpen, dispatcher, fallbackNativeConfirm](auto const& operation, auto const status) {
                if (!dispatcher) {
                    quitDialogOpen->store(false);
                    return;
                }
                const bool queued = dispatcher.TryEnqueue([this, alive, quitDialogOpen, operation, status, fallbackNativeConfirm] {
                    quitDialogOpen->store(false);
                    if (!alive->load()) return;
                    if (shuttingDown_ || exitRequested_) return;
                    if (status == winrt::Windows::Foundation::AsyncStatus::Error) {
                        fallbackNativeConfirm();
                        return;
                    }
                    if (status != winrt::Windows::Foundation::AsyncStatus::Completed) return;
                    try {
                        if (operation.GetResults() == ContentDialogResult::Primary) requestExit();
                    } catch (...) {
                        fallbackNativeConfirm();
                    }
                });
                if (!queued) quitDialogOpen->store(false);
            });
        } catch (...) {
            quitDialogOpen->store(false);
            fallbackNativeConfirm();
        }
    }

    bool recordingIndicatorAvailable() const {
        if (floatingPill_ && floatingPill_->visible()) return true;
        if (!indicatorWindow_ || !indicatorStop_ || !indicatorWindow_.AppWindow().IsVisible()) return false;
        const auto handle = nativeWindowHandle(indicatorWindow_);
        return handle && IsWindowVisible(handle) && !IsIconic(handle) &&
            indicatorStop_.Visibility() == Visibility::Visible;
    }

    bool ensureRecordingIndicator(bool show = true) {
        try {
            if (!indicatorWindow_) {
                indicatorWindow_ = Window();
                indicatorWindow_.AppWindow().Title(trH(StringId::IndicatorWindowTitle));
            applyWindowIcon(indicatorWindow_);
            applyWindowChrome(nativeWindowHandle(indicatorWindow_), shellIsDark_);
                indicatorWindow_.AppWindow().SetPresenter(winrt::Microsoft::UI::Windowing::AppWindowPresenterKind::CompactOverlay);
                resizeWindowLogical(indicatorWindow_, 360, 150);
                auto panel = StackPanel();
                indicatorPanel_ = panel;
                panel.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);
                panel.Background(themeBrush(L"ApplicationPageBackgroundThemeBrush"));
                panel.Padding(Thickness{12, 8, 12, 8});
                panel.Spacing(8);
                indicatorText_ = TextBlock();
                indicatorText_.Text(trH(StringId::IndicatorStartingEllipsis));
                styleText(indicatorText_, 13, FontWeights::SemiBold());
                panel.Children().Append(indicatorText_);
                indicatorStop_ = dangerButton(tr(StringId::CommonStopRecording));
                setAccessible(indicatorStop_, tr(StringId::IndicatorStopA11y));
                indicatorStop_.Click([this](auto const&, auto const&) { stopCapture(); });
                panel.Children().Append(indicatorStop_);
                indicatorWindow_.Content(panel);
                indicatorWindow_.AppWindow().Closing([this](auto const&, auto const& args) {
                    if (!shuttingDown_ && capture_ && capture_->indicator().visible) {
                        args.Cancel(true);
                        window_.Activate();
                    }
                });
                indicatorWindow_.Closed([this](auto const&, auto const&) {
                    indicatorWindow_ = nullptr;
                    indicatorText_ = nullptr;
                    indicatorStop_ = nullptr;
                });
            }
            // Restore Stop before a new Start, but never re-enable a repeat during saving.
            indicatorStop_.IsEnabled(!capture_ || !capture_->indicator().visible || capture_->indicator().stopAvailable);
            // Prepared once, without displaying a false recording indicator.
            if (!show) return indicatorText_ && indicatorStop_ && indicatorStop_.Visibility() == Visibility::Visible;
            if (floatingPill_) {
                graf::windows::FloatingPillState pillState;
                pillState.state = graf::windows::SessionState::starting;
                pillState.stopAvailable = true;
                pillState.hotkeyLabel = micHotkey_ ? micHotkey_->activeLabel() : L"";
                pillState.canHideForSession = tray_ && tray_->available();
                pillState.sessionId = "__starting__";
                floatingPill_->update(pillState);
                if (floatingPill_->visible()) {
                    if (indicatorWindow_ && indicatorWindow_.AppWindow().IsVisible()) indicatorWindow_.AppWindow().Hide();
                    return true;
                }
            }
            indicatorText_.Text(trH(StringId::IndicatorStartingEllipsis));
            indicatorWindow_.AppWindow().Show(false);
            if (!recordingIndicatorAvailable()) throw winrt::hresult_error(E_FAIL);
            return true;
        } catch (...) {
            try { if (indicatorWindow_) indicatorWindow_.Close(); } catch (...) {}
            indicatorWindow_ = nullptr;
            indicatorText_ = nullptr;
            indicatorStop_ = nullptr;
            localActionNotice_ = tr(StringId::IndicatorOpenFailed);
            return false;
        }
    }

    void pauseResumeCapture() {
        pauseResumeCaptureWithOrigin(graf::windows::MicrophoneMuteOrigin::userControl);
    }

    void emitPillNotice(std::wstring title, std::wstring subtitle, graf::windows::FloatingPillNoticeTone tone) {
        ++pillNoticeSequence_;
        activePillNotice_ = graf::windows::FloatingPillNotice{
            std::move(title), std::move(subtitle), tone, pillNoticeSequence_};
    }

    void pauseResumeCaptureWithOrigin(graf::windows::MicrophoneMuteOrigin origin) {
        if (!capture_ || capture_->privacyPending()) return;
        const auto currentState = capture_->indicator().state;
        const auto selectedMic = capture_->selectedMicrophone();
        if (currentState == graf::windows::SessionState::paused) {
            pendingPrivacyResume_ = true;
            pendingPrivacyPause_ = false;
            pendingPrivacyOrigin_ = origin;
            const auto result = capture_->resume();
            if (result.status == graf::windows::TransitionStatus::rejected) {
                pendingPrivacyResume_ = false;
                emitPillNotice(
                    tr(StringId::PillNoticeUnmuteFailedTitle),
                    tr(StringId::PillNoticeUnmuteFailedBody),
                    graf::windows::FloatingPillNoticeTone::warning);
            }
        } else if (currentState == graf::windows::SessionState::recording) {
            const auto apply = micMute_.applyMute(selectedMic, origin);
            pendingPauseOutcome_ = apply.outcome;
            const auto result = capture_->pause();
            if (result.status == graf::windows::TransitionStatus::rejected) {
                micMute_.rollbackAfterFailedPause();
                emitPillNotice(
                    tr(StringId::PillNoticeMuteFailedTitle),
                    tr(StringId::PillNoticeMuteFailedStateBody),
                    graf::windows::FloatingPillNoticeTone::warning);
            } else {
                pendingPrivacyPause_ = true;
                pendingPrivacyResume_ = false;
                pendingPrivacyOrigin_ = origin;
            }
        }
        refreshNativeState();
    }

    void dismissProblemBanner() {
        if (!hasProblemBannerAttention()) return;
        localActionNotice_.clear();
        previousLocalActionNotice_.clear();
        problemBannerDismissed_ = true;
        updateProblemBannerVisibility();
    }

    void showRecordingFlyout(FrameworkElement const& anchor) {
        if (!recordingFlyout_ || !anchor) return;
        applyFlyoutPresenterTheme();
        if (recordingFlyoutContent_) {
            recordingFlyoutContent_.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);
        }
        recordingFlyout_.ShowAt(anchor);
    }

    bool hasTrayUnavailableNotice() const {
        return (tray_ && !tray_->available()) ||
            (trayFailureText_ && trayFailureText_.Visibility() == Visibility::Visible) ||
            (trayExitButton_ && trayExitButton_.Visibility() == Visibility::Visible);
    }

    bool hasProblemBannerAttention() const {
        if (!capture_) return hasTrayUnavailableNotice();
        const auto state = capture_->indicator().state;
        return state == graf::windows::SessionState::failed ||
            state == graf::windows::SessionState::degraded ||
            !capture_->microphonePermissionGranted() ||
            !capture_->privacyActionSummary().empty() ||
            capture_->waitingAfterDrainTimeout() ||
            capture_->custodyAttentionCount() != 0 ||
            !localActionNotice_.empty() ||
            storageWarningAttention_ ||
            hasTrayUnavailableNotice() ||
            (selectedRecordingPanel_ && selectedRecordingPanel_.Visibility() == Visibility::Visible);
    }

    bool shouldShowProblemBanner() const {
        return hasProblemBannerAttention() && !problemBannerDismissed_;
    }

    void updateProblemBannerVisibility() {
        if (!problemBanner_) return;
        const bool attention = hasProblemBannerAttention();
        const bool visible = shouldShowProblemBanner();
        problemBanner_.Visibility(visible ? Visibility::Visible : Visibility::Collapsed);
        if (problemBannerDismissButton_) {
            const bool critical = hasTrayUnavailableNotice() ||
                (selectedRecordingPanel_ && selectedRecordingPanel_.Visibility() == Visibility::Visible);
            problemBannerDismissButton_.Visibility(visible && !critical ? Visibility::Visible : Visibility::Collapsed);
        }
        if (problemAttentionButton_) {
            problemAttentionButton_.Visibility(attention && !visible ? Visibility::Visible : Visibility::Collapsed);
        }
    }

    void showStartupError(std::wstring_view detail) {
        root_.Children().Clear();
        auto error = StackPanel();
        error.Spacing(10);
        error.Margin(Thickness{32, 32, 32, 32});
        auto title = TextBlock();
        title.Text(trH(StringId::AppStartupFailedTitle));
        styleText(title, 22, FontWeights::SemiBold());
        auto message = TextBlock();
        message.Text(detail);
        styleText(message, 13);
        error.Children().Append(title);
        error.Children().Append(message);
        auto quit = styledButton(tr(StringId::CommonQuitGraf));
        quit.Click([this](auto const&, auto const&) { requestExit(); });
        error.Children().Append(quit);
        root_.Children().Append(error);
    }

    static double reminderWallTime() {
        return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
    }

    void playOptionalNotificationSound() {
        if (!shuttingDown_ && !exitRequested_ && capture_ && reminders_ &&
            !capture_->indicator().visible && reminders_->preferences().sound &&
            !reminders_->preferences().quiet && interactionPermit().allowed) MessageBeep(MB_OK);
    }

    struct ProblemTarget {
        graf::windows::LocalProblemContext context;
        std::string sessionId, incidentId;
        std::uint64_t authGeneration = 0, contextEpoch = 0, interactionEpoch = 0, occurredAtMs = 0;
        graf::windows::RecordingNoticePresenter::Clock::time_point expires;
    };

    [[nodiscard]] bool problemContextCurrent(const ProblemTarget& target) const {
        return !shuttingDown_ && !exitRequested_ && capture_ && reminders_ &&
            target.authGeneration == capture_->authGeneration() && target.contextEpoch == reminders_->epoch() &&
            target.context.origin == reminders_->origin() && target.context.owner == reminders_->owner() &&
            target.context.workspace == reminders_->workspace() &&
            capture_->ownsRecordingSession(target.context, target.sessionId);
    }

    [[nodiscard]] bool problemActionCurrent(const ProblemTarget& target) const try {
        if (!problemContextCurrent(target)) return false;
        const auto permit = interactionPermit();
        if (!permit.allowed || permit.epoch == 0 || permit.epoch != target.interactionEpoch) return false;
        const auto problems = capture_->recordingProblems(static_cast<std::uint64_t>(reminderWallTime() * 1000));
        return std::any_of(problems.begin(), problems.end(), [&](const auto& problem) {
            return std::string_view(problem.sessionId) == target.sessionId && std::string_view(problem.incidentId) == target.incidentId &&
                problem.state == graf::windows::LocalProblemState::problem;
        });
    } catch (const std::bad_alloc&) {
        return false;
    }

    void openProblemRecording(const ProblemTarget& target) {
        if (!problemActionCurrent(target)) return;
        if (selectedRecordingRevision_ == std::numeric_limits<std::uint64_t>::max()) return;
        ++selectedRecordingRevision_; // Every explicit choice, including the same recording, revokes older UI results.
        selectedRecording_ = target;
        selectedRecordingDisplayKey_.clear();
        problemBannerDismissed_ = false;
        refreshSelectedRecording();
        updateProblemBannerVisibility();
        openMainWindow();
        const auto alive = alive_;
        // Layout follows expansion; the queued focus must still name the same
        // account/session, not whichever recording became current meanwhile.
        (void)root_.DispatcherQueue().TryEnqueue([this, alive, target] {
            if (!alive->load() || !selectedRecording_ || selectedRecording_->sessionId != target.sessionId ||
                !problemActionCurrent(target) || !selectedRecordingPanel_) return;
            selectedRecordingPanel_.StartBringIntoView();
            (void)selectedRecordingPanel_.Focus(FocusState::Programmatic);
        });
    }

    void reconcileRecordingProblems() try {
        if (!capture_ || !reminders_ || shuttingDown_ || exitRequested_ || capture_->updateAdmissionBlocked()) return;
        using State = graf::windows::LocalProblemState;
        using Clock = graf::windows::RecordingNoticePresenter::Clock;
        const auto now = Clock::now();
        const auto permit = interactionPermit();
        const auto problems = capture_->recordingProblems(static_cast<std::uint64_t>(reminderWallTime() * 1000));
        auto& card = capture_->notificationCard();
        const auto lookup = [&](const ProblemTarget& target) {
            return std::find_if(problems.begin(), problems.end(), [&](const auto& problem) {
                return std::string_view(problem.sessionId) == target.sessionId && std::string_view(problem.incidentId) == target.incidentId;
            });
        };
        const auto actionCurrent = [&](const ProblemTarget& target) {
            const auto problem = lookup(target);
            return permit.allowed && permit.epoch != 0 && permit.epoch == target.interactionEpoch &&
                problemContextCurrent(target) && problem != problems.end() && problem->state == State::problem;
        };
        // Unknown/absent observations revoke UI actions, but never erase the
        // durable incident. Only complete, owned, all-uploaded truth resolves it.
        for (const auto& problem : problems) {
            if (problem.state == graf::windows::LocalProblemState::positivelyResolved &&
                problemStore_.resolveProblem(reminders_->origin(), reminders_->owner(), reminders_->workspace(), problem.incidentId))
                card.resolveProblem(std::string(problem.incidentId.data(), problem.incidentId.size()));
        }
        pendingProblems_.erase(std::remove_if(pendingProblems_.begin(), pendingProblems_.end(), [&](const auto& target) {
            const auto problem = lookup(target);
            return now >= target.expires || !problemContextCurrent(target) || !permit.allowed ||
                permit.epoch != target.interactionEpoch || problem == problems.end() || problem->state != State::problem;
        }), pendingProblems_.end());
        if (presentedProblem_) {
            const bool visible = card.visible() && card.kind() == graf::windows::NoticeKind::problem && card.id() == presentedProblem_->incidentId;
            if (!visible || !actionCurrent(*presentedProblem_)) {
                presentedProblem_.reset();
                if (visible) card.invalidate();
            }
        }
        for (const auto& problem : problems) {
            if (problem.state != State::problem || !problem.fresh || problem.incidentId.size() > 1024) continue;
            if (!problemStore_.claimProblem(reminders_->origin(), reminders_->owner(), reminders_->workspace(), problem.incidentId)) continue;
            const auto expires = now + std::chrono::seconds(300);
            card.recordProblemHistory(std::string(problem.incidentId.data(), problem.incidentId.size()), expires);
            if (reminders_->preferences().quiet) continue;
            if (!permit.allowed || permit.epoch == 0 || pendingProblems_.size() >= 256) continue;
            pendingProblems_.push_back({{reminders_->origin(), reminders_->owner(), reminders_->workspace()},
                std::string(problem.sessionId.data(), problem.sessionId.size()),
                std::string(problem.incidentId.data(), problem.incidentId.size()), capture_->authGeneration(), reminders_->epoch(),
                permit.epoch, problem.occurredAtMs, expires});
        }
        if (reminders_->preferences().quiet) { pendingProblems_.clear(); return; }
        if (!permit.allowed || card.automaticPromptActive() ||
            (card.visible() && static_cast<int>(card.kind()) >= static_cast<int>(graf::windows::NoticeKind::problem))) return;
        if (pendingProblems_.empty()) return;
        const auto next = std::min_element(pendingProblems_.begin(), pendingProblems_.end(), [](const auto& a, const auto& b) {
            return a.occurredAtMs == b.occurredAtMs ? a.incidentId < b.incidentId : a.occurredAtMs < b.occurredAtMs;
        });
        const auto target = *next;
        pendingProblems_.erase(next); // a failed/invalidated show is not replayed
        if (!actionCurrent(target)) return;
        const auto alive = alive_;
        graf::windows::NoticePresentationHooks hooks;
        hooks.beforeFirstShow = [this, alive, target] {
            return alive->load() && Clock::now() < target.expires && problemActionCurrent(target) && !reminders_->preferences().quiet;
        };
        hooks.onPresented = [this, alive, target] {
            if (alive->load() && problemActionCurrent(target)) playOptionalNotificationSound();
        };
        presentedProblem_ = target;
        if (!card.present({graf::windows::NoticeKind::problem, target.incidentId, tr(StringId::NoticeProblemHistory),
                tr(StringId::ProblemCardBody),
                {{tr(StringId::CommonOpenRecording), graf::windows::NoticeAction::openRecording}}}, now, now + std::chrono::seconds(20),
            [this, alive, target](graf::windows::NoticeAction action) {
                if (alive->load() && action == graf::windows::NoticeAction::openRecording && problemActionCurrent(target))
                    openProblemRecording(target);
            }, {}, std::move(hooks))) presentedProblem_.reset();
    } catch (const std::bad_alloc&) {
        // A failed observation revokes only problem actions. It is not proof
        // of resolution and must not erase incidents or cancel other prompts.
        pendingProblems_.clear();
        presentedProblem_.reset();
        selectedRecording_.reset();
        selectedRecordingDisplayKey_.clear();
        if (capture_) {
            auto& card = capture_->notificationCard();
            if (card.visible() && card.kind() == graf::windows::NoticeKind::problem) card.invalidate();
        }
        refreshSelectedRecording();
    }

    [[nodiscard]] bool nativeLocalRemovalContextCurrent(const ProblemTarget& target, std::uint64_t revision) const {
        if (shuttingDown_ || exitRequested_ || !capture_ || !reminders_ || capture_->updateAdmissionBlocked() ||
            !revision || revision != selectedRecordingRevision_ || target.authGeneration != capture_->authGeneration() ||
            capture_->authSessionToken().empty() || !capture_->currentAccount()) return false;
        const auto& account = *capture_->currentAccount();
        const auto permit = interactionPermit();
        // Completion currency deliberately does not require the removed row or its problem to remain present.
        return permit.allowed && permit.epoch != 0 && permit.epoch == target.interactionEpoch &&
            target.contextEpoch == reminders_->epoch() && target.context.origin == reminders_->origin() &&
            target.context.owner == reminders_->owner() && target.context.workspace == reminders_->workspace() &&
            target.context.owner == account.userId && target.context.workspace == account.workspaceId;
    }

    [[nodiscard]] bool selectedLocalRemovalAllowed(const ProblemTarget& target, std::uint64_t revision,
        std::string_view localId, const std::shared_ptr<const graf::windows::ProtectedUploadQueueValue>& snapshot) const {
        if (!nativeLocalRemovalContextCurrent(target, revision) || !selectedRecording_ || pendingLocalRemoval_ ||
            pendingAudioExportId_ || audioExportPanel_ ||
            selectedRecording_->sessionId != target.sessionId || selectedRecording_->incidentId != target.incidentId ||
            capture_->uploadsBusy() || capture_->indicator().visible || localId.empty() || !snapshot) return false;
        const auto observation = capture_->localObservation();
        if (!observation.complete || observation.value != snapshot) return false;
        std::size_t matches = 0;
        bool allowed = false;
        const auto& rows = snapshot->items();
        for (std::size_t index = 0; index < rows.size(); ++index) {
            const auto& row = rows[index];
            if (std::string_view(row.sessionId) != target.sessionId) continue;
            ++matches;
            if (std::string_view(row.localRecordingId) == localId &&
                std::string_view(row.ownerUserId) == target.context.owner &&
                std::string_view(row.ownerWorkspaceId) == target.context.workspace)
                allowed = snapshot->canLocalRemoval(index, target.context.owner, target.context.workspace);
        }
        return matches == 1 && allowed; // A session with multiple packages is not an unambiguous selected local copy.
    }

    void removeSelectedLocalCopy(const ProblemTarget& target, std::uint64_t revision, const std::string& localId) {
        if (!capture_) return;
        const auto observation = capture_->localObservation();
        if (!selectedLocalRemovalAllowed(target, revision, localId, observation.value)) return;
        confirmLocalAction(trH(StringId::LocalDeleteDialogTitle),
            trH(StringId::LocalDeleteDialogBody),
            trH(StringId::LocalDeleteDialogPrimary), [this, target, revision, localId, snapshot = observation.value] {
                if (!nativeLocalRemovalContextCurrent(target, revision)) return;
                if (!selectedLocalRemovalAllowed(target, revision, localId, snapshot)) {
                    localActionNotice_ = tr(StringId::SelectedRecordingDeleteStateChanged);
                    return;
                }
                PendingLocalAction pending{target, target.authGeneration, 0, revision};
                const auto ticket = capture_->requestProtectedLocalRemoval(snapshot, localId, target.authGeneration);
                if (ticket) {
                    pending.ticket = ticket->id;
                    pendingLocalRemoval_ = std::move(pending);
                    localActionNotice_ = tr(StringId::LocalDeleteDeletingNotice);
                } else localActionNotice_ = tr(StringId::SelectedRecordingDeleteStateChanged);
            });
    }

    void refreshSelectedRecording() {
        if (!selectedRecordingPanel_) return;
        if (!selectedRecording_ || !nativeLocalRemovalContextCurrent(*selectedRecording_, selectedRecordingRevision_)) {
            selectedRecording_.reset();
            selectedRecordingDisplayKey_.clear();
            selectedRecordingPanel_.Content(nullptr);
            selectedRecordingStatus_ = nullptr;
            selectedLocalRemovalButton_ = nullptr;
            selectedLocalRecordingId_.clear();
            selectedRecordingPanel_.Visibility(Visibility::Collapsed);
            return;
        }
        const auto target = *selectedRecording_;
        std::wstring detail;
        if (capture_->sessionId() == target.sessionId) {
            const auto& state = capture_->indicator();
            detail = winrt::to_hstring(state.statusText).c_str();
            if (state.state == graf::windows::SessionState::failed) {
                detail += L"\n" + graf::windows::recordingFailureText(
                    graf::windows::effectiveFailureReason(state.reason, capture_->microphonePermissionGranted()),
                    capture_->finalization().trustedPrefixRetained);
            }
        }
        const auto observation = capture_->localObservation();
        const auto context = capture_->localProblemContext();
        std::string localId;
        if (observation.value && observation.complete) for (const auto& item : observation.value->items()) {
            if (std::string_view(item.sessionId) != target.sessionId || std::string_view(item.ownerUserId) != context.owner ||
                std::string_view(item.ownerWorkspaceId) != context.workspace) continue;
                if (!detail.empty()) detail += L"\n";
                detail += winrt::to_hstring(graf::windows::WebView2Host::localRecordingStatus(item)).c_str();
                localId.assign(item.localRecordingId.data(), item.localRecordingId.size());
            break;
        }
        // A busy observation is not a replacement selection. Keep the disabled
        // control's identity until a complete observation proves a different row.
        if (!observation.complete && !selectedRecordingDisplayKey_.empty()) localId = selectedLocalRecordingId_;
        if (observation.complete && localId.empty()) {
            if (!detail.empty()) detail += L"\n";
            detail += AppStrings::Text(StringId::SelectedRecordingLocalUnavailable);
        }
        if (detail.empty()) detail = tr(StringId::SelectedRecordingCheckingStatus);
        const auto revision = selectedRecordingRevision_;
        const auto key = target.sessionId + "\n" + target.incidentId + "\n" + localId + "\n" + std::to_string(revision);
        if (key != selectedRecordingDisplayKey_) {
            auto body = StackPanel(); body.Spacing(6);
            auto title = TextBlock();
            title.Text(trH(StringId::SelectedRecordingTitle));
            styleText(title, 13, FontWeights::SemiBold());
            body.Children().Append(title);
            selectedRecordingStatus_ = TextBlock(); styleText(selectedRecordingStatus_, 13);
            body.Children().Append(selectedRecordingStatus_);
            selectedLocalRemovalButton_ = styledButton(tr(StringId::SelectedRecordingDeleteLocalButton));
            setAccessible(selectedLocalRemovalButton_, tr(StringId::SelectedRecordingDeleteLocalA11y));
            ToolTipService::SetToolTip(selectedLocalRemovalButton_, box_value(trH(StringId::SelectedRecordingDeleteLocalTooltip)));
            const auto alive = alive_;
            selectedLocalRemovalButton_.Click([this, alive, target, revision, localId](auto const&, auto const&) {
                if (!alive->load()) return;
                try { removeSelectedLocalCopy(target, revision, localId); }
                catch (...) { localActionNotice_ = tr(StringId::SelectedRecordingDeleteUpdateFailed); }
            });
            body.Children().Append(selectedLocalRemovalButton_);
            selectedRecordingPanel_.Content(body);
            selectedLocalRecordingId_ = localId;
            selectedRecordingDisplayKey_ = key;
        }
        if (selectedRecordingStatus_.Text() != detail) {
            selectedRecordingStatus_.Text(detail);
            setAccessible(selectedRecordingPanel_, AppStrings::Format(StringId::SelectedRecordingTitleWithDetail, {detail}));
        }
        const auto allowed = selectedLocalRemovalAllowed(target, revision, localId, observation.value);
        if (selectedLocalRemovalButton_.IsEnabled() != allowed) selectedLocalRemovalButton_.IsEnabled(allowed);
        selectedRecordingPanel_.Visibility(Visibility::Visible);
    }

    bool calendarAuthCurrent(const graf::windows::CalendarJoinContext& context, std::uint64_t interactionEpoch) const {
        const auto permit = interactionPermit();
        if (shuttingDown_ || exitRequested_ || !capture_ || capture_->updateAdmissionBlocked() ||
            !permit.allowed || permit.epoch != interactionEpoch || !capture_->currentAccount()) return false;
        const auto& account = *capture_->currentAccount();
        return context.origin == graf::windows::DesktopHttpConfig{}.baseOrigin &&
            context.owner == account.userId && context.workspace == account.workspaceId &&
            context.authGeneration == capture_->authGeneration() && !context.sessionToken.empty() &&
            context.sessionToken == capture_->authSessionToken();
    }

    bool calendarSourceCurrent() {
        if (!calendarFlight_) return false;
        if (hasPendingSharedRoute()) return false;
        const auto& flight = *calendarFlight_;
        const auto& context = flight.context;
        bool source = calendarAuthCurrent(context, flight.interactionEpoch);
        if (flight.document) source = source && cabinet_ && cabinet_->webView().calendarJoinCurrent(*flight.document);
        else if (flight.native) {
            const auto expiry = reminders_ && capture_ ? reminders_->pendingActionExpiry(flight.native->target,
                flight.native->action, reminderWallTime(), capture_->indicator().visible) : std::nullopt;
            source = source && expiry && *expiry == context.actionExpiresAt && reminders_->epoch() == context.sourceEpoch &&
                reminders_->owner() == context.owner && reminders_->workspace() == context.workspace && reminders_->origin() == context.origin;
        } else if (flight.menu) {
            source = source && reminders_ && reminders_->epoch() == context.sourceEpoch &&
                reminders_->owner() == context.owner && reminders_->workspace() == context.workspace &&
                reminders_->origin() == context.origin &&
                reminders_->upcomingCurrent(flight.menu->event, flight.menu->epoch, reminderWallTime()) &&
                std::chrono::steady_clock::now() < context.actionExpiresAt;
        } else source = false;
        return source;
    }

    bool calendarCurrent() {
        if (!calendarFlight_) return false;
        const auto& flight = *calendarFlight_;
        auto context = flight.context;
        const bool source = calendarSourceCurrent();
        if (!source) context = {}; // Revocation, not a replacement native snapshot.
        return calendarJoin_.current(flight.id, context, std::chrono::steady_clock::now());
    }

    bool calendarRetryCurrent() {
        if (!calendarFlight_ || !calendarFlight_->menu) return false;
        if (!calendarSourceCurrent()) { calendarJoin_.cancel(calendarFlight_->id); return false; }
        return calendarJoin_.retryCurrent(calendarFlight_->id, calendarFlight_->context, std::chrono::steady_clock::now());
    }

    void cancelCalendarJoin() {
        if (!calendarFlight_) return;
        calendarJoin_.cancel(calendarFlight_->id);
        calendarLauncher_.cancel(); // Discard only, never SDK Cancel/Close.
        if (calendarDialog_ && !calendarFlight_->hideRequested) {
            calendarFlight_->hideRequested = true;
            try { calendarDialog_.Hide(); } catch (...) {} // Handle/ticket remain owned.
        }
    }

    void publishCalendarResult() {
        if (!calendarFlight_) return;
        const auto result = calendarJoin_.result();
        if (result.state == calendarFlight_->reported.state && result.reason == calendarFlight_->reported.reason) return;
        calendarFlight_->reported = result; // Before a script/dialog/card can reenter.
        if (result.state == graf::windows::CalendarJoinState::failed || result.state == graf::windows::CalendarJoinState::cancelled)
            calendarFlight_->https.clear();
        if (calendarFlight_->document && cabinet_) {
            try { cabinet_->webView().replyCalendarJoin(*calendarFlight_->document, result); }
            catch (...) { cancelCalendarJoin(); }
        } else if (calendarFlight_->native && reminders_ && capture_ &&
            (result.state == graf::windows::CalendarJoinState::failed || result.state == graf::windows::CalendarJoinState::cancelled)) {
            const std::string zone = cabinet_ ? cabinet_->webView().preferredUserTimeZone() : std::string{};
            reminders_->failAction(calendarFlight_->native->target, calendarFlight_->native->action,
                result.reason, reminderWallTime(), capture_->indicator().visible, zone);
        }
    }

    void failCalendarJoin(graf::windows::CalendarJoinReason reason) {
        if (!calendarFlight_) return;
        if (calendarFlight_->retryDialog) cancelCalendarJoin(); // Unknown dialog exit retains ticket, revokes Primary.
        if (calendarCurrent())
            (void)calendarJoin_.finish(calendarFlight_->id, graf::windows::CalendarJoinState::failed, reason,
                calendarFlight_->context, std::chrono::steady_clock::now());
        if (calendarDialog_ && !calendarFlight_->hideRequested) {
            calendarFlight_->hideRequested = true;
            try { calendarDialog_.Hide(); } catch (...) {} // Failed old dialog still needs actual drain.
        }
        publishCalendarResult();
    }

    void beginDocumentCalendarJoin(graf::windows::WebView2Host::CalendarJoinRequest request) {
        beginCalendarJoin(std::move(request), std::nullopt);
    }
    void beginNativeCalendarJoin(ReminderIntent intent) {
        beginCalendarJoin(std::nullopt, std::move(intent));
    }
    void beginMenuCalendarJoin(graf::windows::UpcomingMeetingRow row) {
        beginCalendarJoin(std::nullopt, std::nullopt, std::move(row));
    }
    void beginCalendarJoin(std::optional<graf::windows::WebView2Host::CalendarJoinRequest> document,
        std::optional<ReminderIntent> native, std::optional<graf::windows::UpcomingMeetingRow> menu = std::nullopt) {
        using namespace graf::windows;
        const auto deny = [&](CalendarJoinReason reason) {
            if (document && cabinet_) cabinet_->webView().replyCalendarJoin(*document, {CalendarJoinState::cancelled, reason});
            else if (native && reminders_ && capture_) {
                const std::string zone = cabinet_ ? cabinet_->webView().preferredUserTimeZone() : std::string{};
                reminders_->failAction(native->target, native->action, reason,
                    reminderWallTime(), capture_->indicator().visible, zone);
            }
        };
        if (calendarCalling_ || calendarJoin_.busy() || calendarFlight_ || calendarResolverThread_.joinable()) {
            deny(CalendarJoinReason::busy); return;
        }
        const CustodyMutationScope call(calendarCalling_);
        if (!capture_ || !capture_->currentAccount()) { deny(CalendarJoinReason::notReady); return; }
        CalendarJoinContext context;
        context.origin = DesktopHttpConfig{}.baseOrigin;
        context.owner = capture_->currentAccount()->userId; context.workspace = capture_->currentAccount()->workspaceId;
        context.authGeneration = capture_->authGeneration(); context.sessionToken = capture_->authSessionToken();
        const auto permit = interactionPermit();
        std::string event, request;
        if (document && cabinet_ && cabinet_->webView().calendarJoinCurrent(*document)) {
            context.source = CalendarJoinSource::document; context.sourceEpoch = document->documentGeneration;
            context.sourceIdentity = document->nonce; event = document->intent.eventId; request = document->intent.requestId;
        } else if (native && reminders_) {
            const auto expiry = reminders_->pendingActionExpiry(native->target, native->action, reminderWallTime(), capture_->indicator().visible);
            if (!expiry) { deny(CalendarJoinReason::stale); return; }
            context.source = CalendarJoinSource::nativeAction; context.sourceEpoch = native->target.epoch;
            context.actionExpiresAt = *expiry; request = newSessionId(); context.sourceIdentity = request;
            event = native->target.eventId;
        } else if (menu && reminders_) {
            const auto wallNow = reminderWallTime();
            const auto expiry = MeetingReminderPresenter::upcomingExpiry(menu->event.endsAt, wallNow, std::chrono::steady_clock::now());
            if (!menu->enabled || !expiry || !reminders_->upcomingCurrent(menu->event, menu->epoch, wallNow) ||
                reminders_->epoch() != menu->epoch || reminders_->owner() != context.owner ||
                reminders_->workspace() != context.workspace || reminders_->origin() != context.origin) {
                deny(CalendarJoinReason::stale); return;
            }
            context.source = CalendarJoinSource::nativeAction; context.sourceEpoch = menu->epoch;
            context.actionExpiresAt = *expiry; request = newSessionId(); context.sourceIdentity = request;
            event = menu->event.eventId;
        } else { deny(CalendarJoinReason::notReady); return; }
        if (!calendarAuthCurrent(context, permit.epoch)) { deny(CalendarJoinReason::notReady); return; }
        // All allocating source/context copies precede admission. Moving the
        // prepared flight after begin cannot leave a busy owner without it.
        CalendarFlight flight;
        flight.context = context; flight.interactionEpoch = permit.epoch;
        flight.document = document; flight.native = native; flight.menu = menu;
        const auto ticket = calendarJoin_.begin(event, request, std::move(context), std::chrono::steady_clock::now(), menu.has_value());
        if (!ticket) { deny(CalendarJoinReason::notReady); return; }
        flight.id = ticket->operationId;
        calendarFlight_.emplace(std::move(flight));
        startCalendarResolver(*ticket);
    }

    void startCalendarResolver(const graf::windows::CalendarJoinWork& ticket) {
        using namespace graf::windows;
        calendarFlight_->work = ticket;
        if (!calendarCurrent()) { // No worker was dispatched; drain only this ticket.
            (void)calendarJoin_.complete(ticket, {}, std::chrono::steady_clock::now());
            calendarFlight_->work.reset(); publishCalendarResult(); return;
        }
        try {
            DesktopHttpConfig config;
            config.baseOrigin = calendarFlight_->context.origin; config.workspaceId = calendarFlight_->context.workspace;
            config.sessionToken = calendarFlight_->context.sessionToken; config.confirmedIdentity = capture_->currentAccount();
            config.cancellation = ticket.cancellation;
            std::packaged_task<CalendarJoinResolution()> task([config = std::move(config),
                event = calendarJoin_.eventId(), deadline = ticket.deadline] {
                return DesktopHttpTransport(config).calendarJoinTarget(event, deadline);
            });
            auto future = task.get_future();
            calendarResolverThread_ = std::thread(std::move(task)); // Never detach or capture this.
            calendarResolverFuture_ = std::move(future);
        } catch (...) {
            (void)calendarJoin_.complete(ticket, calendarFlight_->context, std::chrono::steady_clock::now());
            calendarFlight_->work.reset(); failCalendarJoin(CalendarJoinReason::dependencyUnavailable);
        }
    }

    void startCalendarSDK(graf::windows::CalendarJoinWorkKind kind) {
        using namespace graf::windows;
        if (!calendarCurrent()) { publishCalendarResult(); return; }
        const auto ticket = calendarJoin_.work(calendarFlight_->id, kind, calendarFlight_->context, std::chrono::steady_clock::now());
        if (!ticket) return;
        calendarFlight_->work = ticket;
        const auto current = [this] { return calendarCurrent(); };
        const auto result = kind == CalendarJoinWorkKind::query ? calendarLauncher_.query(calendarFlight_->https, current) :
            calendarLauncher_.launch(calendarFlight_->https,
                calendarFlight_->browser ? CalendarLauncherMode::browser : CalendarLauncherMode::native, current);
        if (result == CalendarLauncherStart::started) return;
        if (calendarLauncher_.busy()) { failCalendarJoin(CalendarJoinReason::dependencyUnavailable); return; }
        const bool applicable = calendarJoin_.complete(*ticket, calendarFlight_->context, std::chrono::steady_clock::now());
        calendarFlight_->work.reset();
        if (!applicable || !calendarCurrent()) { publishCalendarResult(); return; }
        if (calendarFlight_->browser) failCalendarJoin(CalendarJoinReason::launchFailed);
        else offerCalendarBrowserRecovery();
    }

    void offerCalendarBrowserRecovery() {
        offerCalendarDialog(false);
    }

    void offerCalendarDialog(bool retry) {
        using namespace graf::windows;
        const auto current = [this, retry] { return retry ? calendarRetryCurrent() : calendarCurrent(); };
        if (!current()) { publishCalendarResult(); return; }
        if (retry) calendarFlight_->retryOffered = true; // One decision per failed attempt, even on rejected dispatch.
        std::optional<CalendarJoinWork> ticket;
        try {
            ticket = retry ? calendarJoin_.retryDialog(calendarFlight_->id, calendarFlight_->context, std::chrono::steady_clock::now()) :
                calendarJoin_.work(calendarFlight_->id, CalendarJoinWorkKind::dialog,
                    calendarFlight_->context, std::chrono::steady_clock::now());
        } catch (...) { cancelCalendarJoin(); return; }
        if (!ticket && retry) cancelCalendarJoin();
        if (!ticket) return;
        calendarFlight_->work = ticket; calendarFlight_->https.clear();
        calendarFlight_->retryDialog = retry;
        calendarFlight_->confirmedAt.reset(); calendarFlight_->hideRequested = false;
        auto failureReason = CalendarJoinReason::launchFailed;
        try {
            if (shuttingDown_ || exitRequested_ || calendarDialogOpen() ||
                quitDialogOpen_->load() || permissionDialogOpen_->load() ||
                localActionDialogOpen_->load() || !root_) {
                failureReason = CalendarJoinReason::dependencyUnavailable;
                throw std::runtime_error("calendar dialog blocked");
            }
            openMainWindow();
            if (!root_.XamlRoot()) {
                failureReason = CalendarJoinReason::dependencyUnavailable;
                throw std::runtime_error("calendar dialog blocked");
            }
            calendarDialog_ = ContentDialog(); calendarDialog_.XamlRoot(root_.XamlRoot());
            calendarDialog_.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);
            calendarDialog_.Title(box_value(trH(retry ? StringId::CalendarDialogRetryTitle : StringId::CalendarDialogAppFailedTitle)));
            calendarDialog_.Content(box_value(trH(retry ? StringId::CalendarDialogRetryBody : StringId::CalendarDialogBrowserBody)));
            calendarDialog_.PrimaryButtonText(trH(retry ? StringId::CalendarDialogRetryPrimary : StringId::CalendarDialogOpenBrowserPrimary));
            calendarDialog_.CloseButtonText(trH(StringId::CommonCancel));
            calendarDialog_.DefaultButton(ContentDialogButton::Close);
            const auto alive = alive_;
            calendarDialog_.PrimaryButtonClick([this, alive, retry, ticket = *ticket](auto const&, auto const&) {
                if (!alive->load() || calendarCalling_ || !calendarFlight_ || !calendarFlight_->work ||
                    calendarFlight_->work->operationId != ticket.operationId || calendarFlight_->work->workId != ticket.workId ||
                    calendarFlight_->confirmedAt || calendarFlight_->hideRequested) return;
                const CustodyMutationScope call(calendarCalling_);
                if (!(retry ? calendarRetryCurrent() : calendarCurrent())) return;
                const auto click = std::chrono::steady_clock::now(); // Includes later UI dispatch/animation delay.
                if (retry && !calendarJoin_.confirmRetry(ticket, calendarFlight_->context, click)) return;
                calendarFlight_->confirmedAt = click;
            });
            if (!current()) {
                (void)calendarJoin_.complete(*ticket, {}, std::chrono::steady_clock::now());
                calendarFlight_->work.reset(); calendarDialog_ = nullptr; publishCalendarResult(); return;
            }
            calendarDialogOperation_ = calendarDialog_.ShowAsync();
            if (!calendarDialogOperation_) throw std::runtime_error("calendar dialog unavailable");
            if (!current()) { calendarFlight_->hideRequested = false; cancelCalendarJoin(); }
        } catch (...) {
            if (calendarDialogOperation_) { failCalendarJoin(CalendarJoinReason::launchFailed); return; }
            calendarDialog_ = nullptr;
            (void)calendarJoin_.complete(*ticket, calendarFlight_->context, std::chrono::steady_clock::now());
            calendarFlight_->work.reset();
            if (retry) cancelCalendarJoin(); else failCalendarJoin(failureReason);
        }
    }

    void pollCalendarJoin() {
        using namespace graf::windows;
        if (!calendarFlight_ || calendarCalling_) return;
        const CustodyMutationScope call(calendarCalling_);
        // current() may itself turn the first deadline tick into a failed
        // attempt. Recheck its fresh menu reservation before revoking Retry.
        if (!calendarCurrent() && !calendarRetryCurrent()) cancelCalendarJoin();
        publishCalendarResult();
        if (calendarFlight_->work) {
            const auto ticket = *calendarFlight_->work;
            if (ticket.kind == CalendarJoinWorkKind::resolver && calendarResolverThread_.joinable()) {
                const auto status = WaitForSingleObject(calendarResolverThread_.native_handle(), 0);
                if (status == WAIT_FAILED) failCalendarJoin(CalendarJoinReason::dependencyUnavailable);
                else if (status == WAIT_OBJECT_0) {
                    // A ready future is not thread exit; the native thread handle
                    // is signalled only after its callable/resources have exited.
                    calendarResolverThread_.join();
                    CalendarJoinResolution result;
                    try { result = calendarResolverFuture_.get(); } catch (...) {}
                    const bool applicable = calendarJoin_.complete(ticket, calendarFlight_->context, std::chrono::steady_clock::now());
                    calendarFlight_->work.reset();
                    if (applicable && calendarCurrent()) {
                        if (result.state != CalendarJoinResolutionState::resolved || !result.target) {
                            const auto reason = result.state == CalendarJoinResolutionState::authRequired ? CalendarJoinReason::authRequired :
                                result.state == CalendarJoinResolutionState::eventUnavailable ? CalendarJoinReason::eventUnavailable :
                                result.state == CalendarJoinResolutionState::invalidTarget ? CalendarJoinReason::invalidTarget :
                                CalendarJoinReason::dependencyUnavailable;
                            failCalendarJoin(reason);
                            if (reason == CalendarJoinReason::authRequired && calendarAuthCurrent(calendarFlight_->context, calendarFlight_->interactionEpoch)) {
                                if (cabinet_) cabinet_->webView().bindUserTimeAccount({}, {}, {}, {}, 0);
                                capture_->setAuthSessionToken({});
                                if (reminders_) reminders_->invalidate();
                                if (cabinet_) (void)cabinet_->open(cabinet_->webView().signInUrl());
                            }
                        } else if (const auto https = CalendarMeetingOpener::validatedHTTPS(result.target->httpsUrl)) {
                            calendarFlight_->https = *https;
                            if (result.authExpiresAt && cabinet_) cabinet_->webView().extendAuthCookieExpiry(calendarFlight_->context.sessionToken, *result.authExpiresAt);
                            if (calendarJoin_.result().state == CalendarJoinState::resolving)
                                (void)calendarJoin_.opening(calendarFlight_->id, calendarFlight_->context, std::chrono::steady_clock::now());
                            publishCalendarResult();
                            if (calendarCurrent()) {
                                if (!CalendarMeetingOpener::nativeTarget(*https)) calendarFlight_->browser = true;
                                startCalendarSDK(calendarFlight_->browser ? CalendarJoinWorkKind::launch : CalendarJoinWorkKind::query);
                            }
                        } else failCalendarJoin(CalendarJoinReason::invalidTarget);
                    }
                }
            } else if (ticket.kind == CalendarJoinWorkKind::query || ticket.kind == CalendarJoinWorkKind::launch) {
                const auto result = calendarLauncher_.poll();
                if (result.state == CalendarLauncherPollState::indeterminate) failCalendarJoin(CalendarJoinReason::dependencyUnavailable);
                else if (result.state == CalendarLauncherPollState::completed) {
                    const bool applicable = calendarJoin_.complete(ticket, calendarFlight_->context, std::chrono::steady_clock::now());
                    calendarFlight_->work.reset();
                    if (applicable && calendarCurrent()) {
                        if (ticket.kind == CalendarJoinWorkKind::query) {
                            if (result.outcome == CalendarLauncherOutcome::available) startCalendarSDK(CalendarJoinWorkKind::launch);
                            else if (result.outcome == CalendarLauncherOutcome::appNotInstalled) {
                                calendarFlight_->browser = true; startCalendarSDK(CalendarJoinWorkKind::launch);
                            } else offerCalendarBrowserRecovery();
                        } else if (result.outcome == CalendarLauncherOutcome::launched) {
                            const auto context = calendarFlight_->context;
                            const auto epoch = calendarFlight_->interactionEpoch;
                            const auto intent = calendarFlight_->native;
                            if (calendarJoin_.finish(calendarFlight_->id, CalendarJoinState::handedOff, CalendarJoinReason::none,
                                context, std::chrono::steady_clock::now())) {
                                if (intent && reminders_ && capture_ && reminders_->completeAction(intent->target, intent->action,
                                    reminderWallTime(), capture_->indicator().visible) && intent->action == NoticeAction::joinAndRecord) {
                                    struct HandoffCleanup {
                                        graf::windows::MeetingReminderPresenter& presenter;
                                        const graf::windows::ReminderActionTarget& target;
                                        ~HandoffCleanup() { presenter.finishHandoff(target); }
                                    } cleanup{*reminders_, intent->target};
                                    recordCapture([this, context, epoch, target = intent->target] {
                                        return calendarAuthCurrent(context, epoch) && reminders_ && capture_ &&
                                            reminders_->handoffRecordingCurrent(target, reminderWallTime(), capture_->indicator().visible) &&
                                            std::chrono::steady_clock::now() < context.actionExpiresAt;
                                    });
                                }
                                publishCalendarResult();
                            }
                        } else if (calendarFlight_->browser) failCalendarJoin(CalendarJoinReason::launchFailed);
                        else offerCalendarBrowserRecovery();
                    }
                }
            } else if (ticket.kind == CalendarJoinWorkKind::dialog && calendarDialogOperation_) {
                try {
                    const auto status = calendarDialogOperation_.Status();
                    if (status == winrt::Windows::Foundation::AsyncStatus::Completed || status == winrt::Windows::Foundation::AsyncStatus::Error) {
                        auto result = ContentDialogResult::None;
                        try { if (status == winrt::Windows::Foundation::AsyncStatus::Completed) result = calendarDialogOperation_.GetResults(); } catch (...) {}
                        calendarDialogOperation_ = nullptr; calendarDialog_ = nullptr;
                        const bool applicable = calendarJoin_.complete(ticket, calendarFlight_->context, std::chrono::steady_clock::now());
                        calendarFlight_->work.reset();
                        if (calendarFlight_->retryDialog) {
                            if (result == ContentDialogResult::Primary && calendarFlight_->confirmedAt &&
                                !calendarFlight_->hideRequested && calendarRetryCurrent()) {
                                const auto resolver = calendarJoin_.retry(calendarFlight_->id, newSessionId(),
                                    calendarFlight_->context, std::chrono::steady_clock::now());
                                if (resolver) {
                                    calendarFlight_->id = resolver->operationId;
                                    calendarFlight_->browser = false; calendarFlight_->retryDialog = false;
                                    calendarFlight_->retryOffered = false; calendarFlight_->hideRequested = false;
                                    calendarFlight_->confirmedAt.reset(); calendarFlight_->https.clear();
                                    publishCalendarResult();
                                    startCalendarResolver(*resolver);
                                } else cancelCalendarJoin();
                            } else cancelCalendarJoin();
                        } else if (applicable && calendarCurrent()) {
                            if (result == ContentDialogResult::Primary && calendarFlight_->confirmedAt) {
                                const auto resolver = calendarJoin_.recover(calendarFlight_->id, calendarFlight_->context, *calendarFlight_->confirmedAt);
                                calendarFlight_->browser = true;
                                if (resolver) startCalendarResolver(*resolver);
                            } else cancelCalendarJoin();
                        }
                    } else if (status != winrt::Windows::Foundation::AsyncStatus::Started) failCalendarJoin(CalendarJoinReason::dependencyUnavailable);
                } catch (...) { failCalendarJoin(CalendarJoinReason::dependencyUnavailable); } // Unknown drain: retain owned handle/ticket.
            }
        }
        publishCalendarResult();
        if (calendarJoin_.result().state == CalendarJoinState::failed && calendarFlight_->menu &&
            !calendarFlight_->retryOffered && !calendarFlight_->work && !calendarResolverThread_.joinable() &&
            !calendarLauncher_.busy() && !calendarDialogOperation_ && calendarRetryCurrent())
            offerCalendarDialog(true); // Actual old drain precedes new owned failure UI.
        if (!calendarJoin_.busy() && !calendarResolverThread_.joinable() && !calendarLauncher_.busy() && !calendarDialogOperation_)
            calendarFlight_.reset();
    }

    void reconcileRecordingNotices() {
        reconcileRecordingProblems();
        if (!capture_ || shuttingDown_ || exitRequested_ || capture_->updateAdmissionBlocked() ||
            !interactionPermit().allowed) return;
        const auto steadyNow = std::chrono::steady_clock::now();
        (void)capture_->notificationCard().presentPendingShort(steadyNow);
        if (reminders_) reminders_->reconcileSummaries(reminderWallTime(), steadyNow);
    }

    void queueRecordingNoticeReconcile() {
        if (recordingNoticeReconcileQueued_ || shuttingDown_ || exitRequested_) return;
        const auto alive = alive_;
        recordingNoticeReconcileQueued_ = root_.DispatcherQueue().TryEnqueue(
            winrt::Microsoft::UI::Dispatching::DispatcherQueuePriority::High, [this, alive] {
                if (!alive->load()) return;
                recordingNoticeReconcileQueued_ = false;
                if (shuttingDown_ || exitRequested_ || shellMutations_ || !capture_ ||
                    capture_->updateAdmissionBlocked() || capture_->notificationCard().occupied() ||
                    observedAuthGeneration_ != capture_->authGeneration() ||
                    observedNetworkAccount_ != capture_->currentAccount().has_value()) return;
                const auto permit = interactionPermit();
                if (!permit.allowed || permit.epoch != notificationInteractionEpoch_) return;
                // Context changes and nested shell work fall back to the normal
                // pass. Never replay a candidate or a timestamp from the close.
                const CustodyMutationScope mutation(shellMutations_);
                try {
                    bindNotificationContext();
                    reconcileRecordingNotices();
                } catch (...) {} // The ordinary pass remains armed.
            });
    }

    void refreshMeetingReminders() {
        if (!reminders_ || !capture_ || shuttingDown_ || capture_->updateAdmissionBlocked()) return;
        const auto generation = capture_->authGeneration();
        const auto now = GetTickCount64();
        if (reminderRejectedGeneration_ && *reminderRejectedGeneration_ == generation &&
            lastReminderRequest_ && now - lastReminderRequest_ < 30000) return;
        reminderRejectedGeneration_.reset();
        const auto account = capture_->currentAccount();
        if (!account) {
            if (!reminders_->owner().empty()) reminders_->invalidate();
            refreshLocalNotificationSettings();
            return;
        }
        reminders_->bind(account->userId, account->workspaceId, graf::windows::DesktopHttpConfig{}.baseOrigin);
        refreshLocalNotificationSettings();
        if (!interactionPermit().allowed) return;
        if (reminderFuture_.valid() && reminderFuture_.wait_for(std::chrono::seconds(0)) == std::future_status::ready) {
            graf::windows::CalendarReminderResponse response;
            try { response = reminderFuture_.get(); } catch (...) {}
            const auto intent = reminderFlightAction_; reminderFlightAction_.reset();
            const auto request = std::move(reminderRequestIdentity_);
            reminderRequestIdentity_ = {};
            if (request.matches(capture_->authGeneration(), reminders_->epoch(), capture_->authSessionToken()) &&
                (!reminderCancellation_ || !reminderCancellation_->load())) {
                if (const auto expiry = response.renewedSessionExpiry(static_cast<std::int64_t>(reminderWallTime()));
                    expiry && cabinet_) cabinet_->webView().extendAuthCookieExpiry(request.sessionToken, *expiry);
                if (response.snapshot && reminders_->update(std::move(*response.snapshot), request.epoch)) {
                    if (intent) {
                        if (intent->action == graf::windows::NoticeAction::record &&
                            reminders_->completeAction(intent->target, intent->action, reminderWallTime(), capture_->indicator().visible)) recordCapture();
                        else localActionNotice_ = tr(StringId::ReminderActionMeetingChanged);
                    }
                } else {
                    reminders_->calendarFailed(response.temporarilyUnavailable(), reminderWallTime());
                    if (intent) localActionNotice_ = tr(StringId::ReminderActionVerifyFailed);
                    if (response.status == 401 || response.status == 403) {
                        resetSummarySync();
                        reminders_->invalidate(); reminderRejectedGeneration_ = generation;
                        pendingReminderAction_.reset(); return;
                    }
                }
            }
        }
        if (!reminderFuture_.valid() && (!lastReminderRequest_ || now - lastReminderRequest_ >= 30000 || pendingReminderAction_)) {
            lastReminderRequest_ = now;
            graf::windows::DesktopHttpConfig config;
            config.sessionToken = capture_->authSessionToken(); config.workspaceId = account->workspaceId;
            config.confirmedIdentity = account;
            config.scopedAccount = graf::windows::DeletionScope{account->userId, account->workspaceId};
            reminderCancellation_ = std::make_shared<std::atomic_bool>(false); config.cancellation = reminderCancellation_;
            reminderRequestIdentity_ = {generation, reminders_->epoch(), config.sessionToken};
            reminderFlightAction_ = pendingReminderAction_; pendingReminderAction_.reset();
            std::packaged_task<graf::windows::CalendarReminderResponse()> task([config = std::move(config)] {
                const auto response = graf::windows::DesktopHttpTransport(config).notificationContext(*config.scopedAccount);
                const auto context = response.accepted() ? graf::windows::DesktopApiClient::decodeNotificationContext(response.body) : std::nullopt;
                if (!context || context->userId != config.confirmedIdentity->userId || context->workspaceId != config.workspaceId)
                    return graf::windows::CalendarReminderResponse{response.status, std::nullopt, std::nullopt,
                        response.nativeError, response.transportFailed};
                auto result = graf::windows::DesktopApiClient::calendarReminders(config);
                result.inheritAuthExpiry(response.authExpiresAt);
                return result;
            });
            try { auto future = task.get_future(); std::thread(std::move(task)).detach(); reminderFuture_ = std::move(future); }
            catch (...) { reminders_->calendarFailed(false, reminderWallTime()); reminderFlightAction_.reset(); reminderRequestIdentity_ = {}; }
        }
        const std::string zone = cabinet_ ? cabinet_->webView().preferredUserTimeZone() : std::string{};
        reminders_->reconcile(reminderWallTime(), std::chrono::steady_clock::now(), capture_->indicator().visible, zone);
    }

    void resetSummarySync() {
        if (summarySyncCancellation_) summarySyncCancellation_->store(true);
        summarySyncRequestIdentity_ = {};
        summarySyncTracker_.reset();
        summarySyncRejectedGeneration_.reset();
        lastSummarySyncRequest_ = 0;
        summarySyncDeferUntil_ = 0;
        summarySyncPendingNow_ = false;
    }

    void observeSummaryTargets(const std::vector<graf::windows::DesktopHttpTransport::SummarySyncTarget>& targets) {
        if (!reminders_) return;
        const auto values = summarySyncTracker_.buildObservations(targets);
        std::vector<graf::windows::SummaryOutcomeObservation> observations;
        observations.reserve(values.size());
        for (const auto& value : values) {
            observations.push_back({value.sessionId, value.meetingId, {}, value.summaryStatus, value.deletionState});
        }
        reminders_->observeSummaryOutcomes(observations, reminderWallTime(), std::chrono::steady_clock::now());
    }

    void refreshSummaryStatuses() {
        if (!reminders_ || !capture_ || shuttingDown_ || exitRequested_ || capture_->updateAdmissionBlocked()) return;
        const auto generation = capture_->authGeneration();
        const auto now = GetTickCount64();
        const auto account = capture_->currentAccount();
        if (!account) {
            resetSummarySync();
            return;
        }
        if (reminders_->owner().empty()) return;
        const auto maybeTargets = capture_->uploadedSummaryTargets();
        if (!maybeTargets) return; // Incomplete local queue observation must never prune tracker/cards.
        const auto& targets = *maybeTargets;
        bool pruned = summarySyncTracker_.prune(targets);
        if (summarySyncTracker_.noteSnapshot(targets)) summarySyncPendingNow_ = true;
        bool observed = false;
        if (summarySyncFuture_.valid() && summarySyncFuture_.wait_for(std::chrono::seconds(0)) == std::future_status::ready) {
            graf::windows::DesktopHttpTransport::SummarySyncBatchResponse batch;
            try { batch = summarySyncFuture_.get(); } catch (...) {}
            const auto request = std::move(summarySyncRequestIdentity_);
            summarySyncRequestIdentity_ = {};
            lastSummarySyncRequest_ = now;
            if (request.matches(generation, reminders_->epoch(), capture_->authSessionToken()) &&
                (!summarySyncCancellation_ || !summarySyncCancellation_->load())) {
                const auto nowSec = static_cast<std::int64_t>(reminderWallTime());
                if (batch.authErrorStatus == 0 && batch.authExpiresAt && *batch.authExpiresAt > nowSec && cabinet_) {
                    cabinet_->webView().extendAuthCookieExpiry(request.sessionToken, *batch.authExpiresAt);
                }
                if (batch.authErrorStatus == 401 || batch.authErrorStatus == 403) {
                    if (pruned) observeSummaryTargets(targets);
                    summarySyncRejectedGeneration_ = generation;
                    summarySyncPendingNow_ = false;
                    return;
                }
                summarySyncRejectedGeneration_.reset();
                if (batch.retryAfterSeconds > 0) {
                    summarySyncDeferUntil_ = now + static_cast<ULONGLONG>(batch.retryAfterSeconds) * 1000ULL;
                }
                summarySyncTracker_.applyBatch(batch, now);
                pruned = summarySyncTracker_.prune(targets) || pruned;
                observeSummaryTargets(targets);
                observed = true;
            }
        }
        if (pruned && !observed) observeSummaryTargets(targets);
        if (summarySyncRejectedGeneration_ && *summarySyncRejectedGeneration_ == generation &&
            lastSummarySyncRequest_ && now - lastSummarySyncRequest_ < 30000) return;
        if (summarySyncDeferUntil_ && now < summarySyncDeferUntil_) return;
        const bool due = !lastSummarySyncRequest_ || now - lastSummarySyncRequest_ >= 30000 ||
            (summarySyncPendingNow_ && now - lastSummarySyncRequest_ >= 2000);
        if (summarySyncFuture_.valid() || !due || !interactionPermit().allowed) return;
        auto batchTargets = summarySyncTracker_.selectTargets(targets, now);
        if (batchTargets.empty()) {
            summarySyncPendingNow_ = false;
            return;
        }
        summarySyncPendingNow_ = false;
        lastSummarySyncRequest_ = now;
        graf::windows::DesktopHttpConfig config;
        config.sessionToken = capture_->authSessionToken();
        config.workspaceId = account->workspaceId;
        config.confirmedIdentity = account;
        config.scopedAccount = graf::windows::DeletionScope{account->userId, account->workspaceId};
        summarySyncCancellation_ = std::make_shared<std::atomic_bool>(false);
        config.cancellation = summarySyncCancellation_;
        summarySyncRequestIdentity_ = {generation, reminders_->epoch(), config.sessionToken};
        std::packaged_task<graf::windows::DesktopHttpTransport::SummarySyncBatchResponse()> task(
            [config = std::move(config), batchTargets = std::move(batchTargets)] {
                return graf::windows::DesktopHttpTransport::fetchSummarySyncBatch(
                    config, batchTargets, std::chrono::steady_clock::now() + std::chrono::seconds(20));
            });
        try {
            auto future = task.get_future();
            std::thread(std::move(task)).detach();
            summarySyncFuture_ = std::move(future);
        } catch (...) {
            summarySyncRequestIdentity_ = {};
        }
    }

    void publishCaptureState() {
        const auto& snapshot = capture_->indicator();
        const bool active = snapshot.visible;
        const bool degraded = snapshot.state == graf::windows::SessionState::degraded;
        const bool paused = snapshot.state == graf::windows::SessionState::paused;
        const bool starting = snapshot.state == graf::windows::SessionState::starting;
        const bool stopping = snapshot.state == graf::windows::SessionState::stopping ||
            snapshot.state == graf::windows::SessionState::finalizing;
        const bool microphoneLost = degraded &&
            snapshot.reason == graf::windows::ReasonCode::microphoneEndpointUnavailable;
        captureStatus_.Text(winrt::to_hstring(snapshot.statusText));
        std::wstring timer;
        if (active && recordingStartedAt_ != 0) {
            const auto seconds = (GetTickCount64() - recordingStartedAt_) / 1000;
            timer = graf::windows::FloatingPillLayout::formatElapsed(seconds);
        }
        std::wstring fullIndicatorText(winrt::to_hstring(snapshot.statusText +
            trUtf8(microphoneLost ? StringId::StripSuffixMicLost : paused ? StringId::StripSuffixSystemOnly
                    : StringId::StripSuffixSystemAndMic)).c_str());
        if (!timer.empty()) fullIndicatorText += L" · " + timer;
        std::wstring compactLabel = tr(starting ? StringId::TitleBarCapsuleStarting :
            stopping ? StringId::TitleBarCapsuleSaving :
            degraded ? StringId::TitleBarCapsuleSystemOnly :
            paused ? StringId::TitleBarCapsuleMicMuted : StringId::TitleBarCapsuleRecording);
        if (!timer.empty() && !starting && !stopping) compactLabel += L" · " + timer;
        recordingStripText_.Text(compactLabel);
        setAccessible(recordingStripText_, fullIndicatorText);
        if (recordingCapsuleStatusButton_) {
            setAccessible(recordingCapsuleStatusButton_, fullIndicatorText, tr(StringId::TitleBarCapsuleDetailsHelp));
        }
        if (recordingProgressRing_) {
            const bool busy = starting || stopping;
            recordingProgressRing_.IsActive(busy);
            recordingProgressRing_.Visibility(busy ? Visibility::Visible : Visibility::Collapsed);
        }
        if (recordingStatusDot_) {
            recordingStatusDot_.Visibility((starting || stopping) ? Visibility::Collapsed : Visibility::Visible);
        }
        if (recordingStatusDot_ && recordingCapsule_) {
            const auto accentBrush = (paused || degraded) ? themeBrush(L"GrafWarningBrush")
                : (starting || stopping) ? themeBrush(L"GrafAccentBrush")
                : themeBrush(L"GrafDangerSolidBrush");
            recordingStatusDot_.Background(accentBrush);
            recordingCapsule_.BorderBrush(accentBrush);
        }
        if (indicatorWindow_) {
            indicatorStop_.IsEnabled(snapshot.stopAvailable);
            indicatorText_.Text(fullIndicatorText);
            setAccessible(indicatorText_, fullIndicatorText);
        }
        setAccessible(captureStatus_, std::wstring(captureStatus_.Text().c_str()));
        if (pauseButton_) {
            const bool pendingPrivacy = capture_->privacyPending();
            if (!lastPauseVisualInitialized_ || lastPauseVisualPaused_ != paused || lastPauseVisualPending_ != pendingPrivacy) {
                lastPauseVisualInitialized_ = true;
                lastPauseVisualPaused_ = paused;
                lastPauseVisualPending_ = pendingPrivacy;
                const auto labelId = pendingPrivacy ? StringId::CommonWaitEllipsis : paused ? StringId::CommonUnmuteMicrophone : StringId::CommonMuteMicrophone;
                const auto tipId = pendingPrivacy ? StringId::CommonWaitEllipsis : paused ? StringId::TitleBarUnmuteTooltip : StringId::TitleBarMuteTooltip;
                FontIcon micGlyph;
                micGlyph.Glyph(paused ? L"\uEC54" : L"\uE720");
                micGlyph.FontSize(13);
                pauseButton_.Content(micGlyph);
                if (graf::windows::shellHighContrast()) {
                    pauseButton_.ClearValue(Control::BackgroundProperty());
                    pauseButton_.ClearValue(Control::ForegroundProperty());
                } else {
                    auto res = pauseButton_.Resources();
                    if (paused) {
                        const auto bg = themeBrush(L"GrafWarningTintBrush");
                        const auto fg = themeBrush(L"GrafWarningBrush");
                        res.Insert(box_value(L"ButtonBackground"), bg);
                        res.Insert(box_value(L"ButtonForeground"), fg);
                        res.Insert(box_value(L"ButtonForegroundPointerOver"), fg);
                        pauseButton_.Background(bg);
                        pauseButton_.Foreground(fg);
                    } else {
                        const auto transparent = SolidColorBrush(winrt::Microsoft::UI::Colors::Transparent());
                        const auto muted = themeBrush(L"GrafMutedTextBrush");
                        res.Insert(box_value(L"ButtonBackground"), transparent);
                        res.Insert(box_value(L"ButtonForeground"), muted);
                        res.Insert(box_value(L"ButtonForegroundPointerOver"), themeBrush(L"GrafTextBrush"));
                        pauseButton_.Background(transparent);
                        pauseButton_.Foreground(muted);
                    }
                }
                ToolTipService::SetToolTip(pauseButton_, box_value(trH(tipId)));
                setAccessible(pauseButton_, tr(labelId));
            }
            pauseButton_.IsEnabled(!pendingPrivacy && !degraded && (snapshot.state == graf::windows::SessionState::recording || paused));
            pauseButton_.Visibility(active && !degraded ? Visibility::Visible : Visibility::Collapsed);
        }
        stopButton_.IsEnabled(snapshot.stopAvailable);
        if (tray_) tray_->setState(snapshot, canStartRecording(), exitRequested_, capture_->privacyPending());
    }

    void refreshNativeState() {
        pollCalendarJoin(); // Drain never depends on interactionPermit/account/admission.
        if (!capture_ || shuttingDown_) return;
        refreshUpdateWindow();
        if (exitRequested_) {
            if (!exitMuteCleanedUp_) {
                exitMuteCleanedUp_ = true;
                if (micHotkey_) micHotkey_->deactivate();
                if (floatingPill_) floatingPill_->hide();
                micMute_.endMonitoringAndRestore();
            }
            capture_->pollHealth();
            if (shellExitJobsDrained()) capture_->shutdown();
            capture_->pollUploads(); // Drain ACK/cancelled work even though new actions are closed.
            pollLocalRecordingRemoval();
            pollDeletionSelection();
            publishCaptureState();
            if (exitWorkDrained()) window_.Close();
            return;
        }
        const CustodyMutationScope mutation(shellMutations_);
        refreshNotificationInteraction(); // before workers or any card can accept an old decision
        if (shellHighContrast() != shellHighContrast_ ||
            (announcedAppearance_ == "system" && systemThemeIsDark() != shellIsDark_)) {
            const auto theme = announcedAppearance_;
            applyCabinetAppearance(theme);
        }
        applyPendingActivation();
        pollDesktopAuthExchange();
        if (!capture_->updateAdmissionBlocked() && attribution_ && capture_->currentAccount() &&
            attributionAccountGeneration_ != capture_->authGeneration()) {
            // Only a server-confirmed account marks the optional attribution.
            // Record an attempt per generation; failed analytics storage never
            // retries on every UI tick or blocks the connected account.
            attributionAccountGeneration_ = capture_->authGeneration();
            try { (void)attribution_->markAccountConnected(attributionNow()); } catch (...) {}
        }
        capture_->pollHealth();
        capture_->tickNotice();
        micMute_.drainPendingEvents();
        {
            const auto currentState = capture_->indicator().state;
            const bool pendingPrivacy = capture_->privacyPending();
            if (pendingPrivacyResume_ && currentState == graf::windows::SessionState::recording) {
                const bool restored = micMute_.restoreForResume(capture_->selectedMicrophone(), pendingPrivacyOrigin_);
                pendingPrivacyResume_ = false;
                if (restored) {
                    emitPillNotice(
                        tr(StringId::PillNoticeMicUnmutedTitle),
                        tr(StringId::PillNoticeMicUnmutedBody),
                        graf::windows::FloatingPillNoticeTone::unmuted);
                } else {
                    emitPillNotice(
                        tr(StringId::PillNoticeMicStillMutedSystemTitle),
                        tr(StringId::PillNoticeMicStillMutedSystemBody),
                        graf::windows::FloatingPillNoticeTone::warning);
                }
            } else if (pendingPrivacyPause_ && !pendingPrivacy) {
                pendingPrivacyPause_ = false;
                if (currentState == graf::windows::SessionState::paused) {
                    const auto liveScope = micMute_.activeScope();
                    if (liveScope == graf::windows::MicrophoneMuteScope::externalUnmuteConflict) {
                        // Не затираем предупреждение о внешнем включении микрофона.
                    } else if (pendingPauseOutcome_ == graf::windows::SystemMicrophoneMuteApplyOutcome::mutedSystemAndRecording &&
                               liveScope == graf::windows::MicrophoneMuteScope::systemAndRecording) {
                        emitPillNotice(
                            tr(StringId::PillNoticeMicMutedEverywhereTitle),
                            tr(StringId::PillNoticeMicMutedEverywhereBody),
                            graf::windows::FloatingPillNoticeTone::mutedSystem);
                    } else if (pendingPauseOutcome_ == graf::windows::SystemMicrophoneMuteApplyOutcome::alreadyMutedExternally ||
                               liveScope == graf::windows::MicrophoneMuteScope::externalSystem) {
                        emitPillNotice(
                            tr(StringId::PillNoticeMicMutedSyncedTitle),
                            tr(StringId::PillNoticeMicMutedSyncedBody),
                            graf::windows::FloatingPillNoticeTone::mutedSystem);
                    } else {
                        emitPillNotice(
                            tr(StringId::PillNoticeMicMutedRecordingOnlyTitle),
                            tr(StringId::PillNoticeMicMutedRecordingOnlyBody),
                            graf::windows::FloatingPillNoticeTone::mutedRecordingOnly);
                    }
                } else {
                    micMute_.rollbackAfterFailedPause();
                    emitPillNotice(
                        tr(StringId::PillNoticeMuteFailedTitle),
                        tr(StringId::PillNoticeMuteFailedPauseBody),
                        graf::windows::FloatingPillNoticeTone::warning);
                }
            } else if ((pendingPrivacyPause_ || pendingPrivacyResume_) && !pendingPrivacy &&
                       currentState != graf::windows::SessionState::recording &&
                       currentState != graf::windows::SessionState::paused) {
                if (pendingPrivacyPause_) micMute_.rollbackAfterFailedPause();
                pendingPrivacyPause_ = false;
                pendingPrivacyResume_ = false;
            }
            if (!pendingPrivacy && !pendingPrivacyPause_ && !pendingPrivacyResume_ && pendingExternalMicEvent_) {
                const auto queued = *pendingExternalMicEvent_;
                pendingExternalMicEvent_.reset();
                const auto st = capture_->indicator().state;
                if (queued.shouldMute && st == graf::windows::SessionState::recording) {
                    pauseResumeCaptureWithOrigin(queued.origin);
                    return;
                }
                if (!queued.shouldMute && st == graf::windows::SessionState::paused) {
                    pauseResumeCaptureWithOrigin(queued.origin);
                    return;
                }
            }
        }
        if (capture_->indicator().state == graf::windows::SessionState::recording && recordingStartedAt_ == 0) {
            recordingStartedAt_ = GetTickCount64();
        }
        refreshShellPalette(shellIsDark_);
        if (cabinet_) {
            backButton_.IsEnabled(cabinet_->webView().canGoBack());
            forwardButton_.IsEnabled(cabinet_->webView().canGoForward());
        }
        updateTitleBarInsets();
        const auto now = GetTickCount64();
        const bool wokeFromSleep = lastStateTick_ && now - lastStateTick_ > 5000;
        if (wokeFromSleep) capture_->recover(graf::windows::RecoveryTrigger::wake);
        lastStateTick_ = now;
        // The ordinary cadence, held back while the server is asking for a pause:
        // a 429 answered with Retry-After must not be followed by a retry the
        // server already refused.
        if (now - lastUploadRecovery_ >= 30000 && capture_->uploadDeferralRemainingMs() == 0) {
            capture_->recover(graf::windows::RecoveryTrigger::scheduled);
            lastUploadRecovery_ = now;
        }
        // The server asks this device to remove the local copies of a meeting it
        // deleted. The pass runs at most once a minute, and only while nothing else
        // owns the files.
        if (now - lastLocalPurge_ >= 60000) {
            lastLocalPurge_ = now;
            startLocalPurgePass();
        }
        capture_->pollUploads();
        synchronizeAuthGeneration();
        pollLocalRecordingSend();
        pollLocalRecordingRemoval();
        pollDeletionSelection();
        updateLocalRecordings();
        pollLocalAudioExport();
        if (now - lastReadinessCheck_ >= 2000) {
            capture_->refreshReadiness();
            lastReadinessCheck_ = now;
        }
        capture_->refreshPermission();
        if (permissionCompanion_.visible()) {
            permissionCompanion_.update({
                appDisplayName_,
                capture_->microphonePermissionGranted(),
                shellIsDark_
            });
        }
        refreshOnboardingOverlay();
        publishOnboardingBridgeState(false);
        refreshAutomaticRecording();
        refreshMeetingTargetRegistry(wokeFromSleep);
        refreshMeetingDetectionTelemetryUpload();
        bindNotificationContext();
        reconcileRecordingNotices();
        refreshSelectedRecording();
        refreshMeetingReminders();
        refreshSummaryStatuses();
        const auto storageWarning = capture_->storageWarningText();
        storageWarningAttention_ = !storageWarning.empty();
        if (localActionNotice_ != previousLocalActionNotice_) {
            previousLocalActionNotice_ = localActionNotice_;
            problemBannerDismissed_ = false;
        }
        const bool drainTimeout = capture_->waitingAfterDrainTimeout();
        if (drainTimeout && !lastDrainTimeout_) problemBannerDismissed_ = false;
        lastDrainTimeout_ = drainTimeout;
        if (!hasProblemBannerAttention()) problemBannerDismissed_ = false;
        const auto& snapshot = capture_->indicator();
        const bool active = snapshot.visible;
        const auto& finalization = capture_->finalization();
        diagnosticsButton_.Visibility(!active && !capture_->diagnostics().empty() ? Visibility::Visible : Visibility::Collapsed);
        std::wstring outcome;
        if (drainTimeout) {
            outcome = tr(StringId::InspectorDrainTimeout);
        } else if (snapshot.state == graf::windows::SessionState::failed) {
            // Причина называется прямо: отказ в доступе к микрофону, отключённое
            // устройство и нехватка места требуют разных действий человека.
            outcome = graf::windows::recordingFailureText(
                graf::windows::effectiveFailureReason(snapshot.reason, capture_->microphonePermissionGranted()),
                finalization.trustedPrefixRetained);
        }
        else if (snapshot.state == graf::windows::SessionState::savedLocal) outcome = tr(StringId::InspectorSavedLocal);
        if (!localActionNotice_.empty()) {
            if (!outcome.empty()) outcome += L"\n";
            outcome += localActionNotice_;
        }
        const auto custodySummary = capture_->custodySummary();
        const bool custodyAttention = capture_->custodyAttentionCount() != 0;
        if (custodyAttention && outcome.empty() && !custodySummary.empty()) {
            outcome = custodySummary;
        }
        captureOutcomeText_.Text(outcome);
        captureOutcomeText_.Visibility(outcome.empty() ? Visibility::Collapsed : Visibility::Visible);
        updateMicrophoneChoices();
        microphonePicker_.IsEnabled(!active);
        const std::wstring micStatusLine = !microphoneSettingError_.empty()
            ? microphoneSettingError_
            : active
                ? (capture_->sourceSummary() + L"\n" + tr(StringId::SettingsMicLockedWhileRecording))
                : capture_->sourceSummary();
        microphoneSourceText_.Text(micStatusLine);
        microphoneSourceText_.Foreground(themeBrush(!microphoneSettingError_.empty() ? L"GrafDangerBrush" : L"GrafMutedTextBrush"));
        privacyNotice_.Visibility(active ? Visibility::Visible : Visibility::Collapsed);
        const bool permissionMissing = !capture_->microphonePermissionGranted();
        const bool needsSetupAccess = permissionMissing && !capture_->allowSystemAudioOnly();
        const bool degraded = snapshot.state == graf::windows::SessionState::degraded;
        const bool paused = snapshot.state == graf::windows::SessionState::paused;
        const bool microphoneLost = degraded &&
            snapshot.reason == graf::windows::ReasonCode::microphoneEndpointUnavailable;
        if (problemBannerIcon_) {
            const bool isError = snapshot.state == graf::windows::SessionState::failed || drainTimeout;
            const bool isInfoOnly = !isError && !permissionMissing && !degraded && !storageWarningAttention_ &&
                !custodyAttention && !hasTrayUnavailableNotice() && !localActionNotice_.empty();
            problemBannerIcon_.Glyph(isError ? L"\uEA39" : isInfoOnly ? L"\uE946" : L"\uE7BA");
            problemBannerIcon_.Foreground(themeBrush(isError ? L"GrafDangerBrush" : isInfoOnly ? L"GrafAccentBrush" : L"GrafWarningBrush"));
        }
        const auto privacySummary = capture_->privacyActionSummary();
        std::wstring readinessText = microphoneLost ? tr(StringId::InspectorMicLostActive) :
            active && !privacySummary.empty() ? privacySummary : active ? tr(paused ? StringId::InspectorMicMutedActive
                                                             : StringId::InspectorActiveBoth)
                                   : capture_->readinessSummary();
        // Last storage observation explains pressure; it never grants or blocks Start.
        const bool storageNoticeState = !active || snapshot.state == graf::windows::SessionState::recording || paused;
        if (storageNoticeState && !permissionMissing && !microphoneLost && privacySummary.empty() && !drainTimeout &&
            snapshot.state != graf::windows::SessionState::failed && snapshot.reason == graf::windows::ReasonCode::none) {
            if (!storageWarning.empty()) {
                readinessText += L"\n";
                readinessText += storageWarning;
            }
        }
        readinessText_.Text(readinessText);
        setAccessible(readinessText_, readinessText);
        if (idleRecordingControls_) idleRecordingControls_.Visibility(active ? Visibility::Collapsed : Visibility::Visible);
        if (recordingCapsule_) recordingCapsule_.Visibility(active ? Visibility::Visible : Visibility::Collapsed);
        recordButton_.Visibility(active ? Visibility::Collapsed : Visibility::Visible);
        if (!lastRecordNeedsPermissionInitialized_ || lastRecordNeedsPermission_ != needsSetupAccess) {
            lastRecordNeedsPermissionInitialized_ = true;
            lastRecordNeedsPermission_ = needsSetupAccess;
            styleSplitButtonMode(recordButton_, needsSetupAccess);
            styleSplitButtonMode(recordingOptionsButton_, needsSetupAccess);
            if (splitDivider_) {
                splitDivider_.Background(themeBrush(needsSetupAccess ? L"GrafWarningButtonBgBrush" : L"GrafAccentSolidBrush"));
            }
            if (splitLine_) {
                splitLine_.Background(themeBrush(needsSetupAccess ? L"GrafWarningButtonFgBrush" : L"GrafAccentForegroundBrush"));
            }
            if (recordButtonIcon_) {
                recordButtonIcon_.Glyph(needsSetupAccess ? L"\uE7BA" : L"\uEA3B");
            }
            if (recordButtonLabel_) {
                recordButtonLabel_.Text(trH(needsSetupAccess ? StringId::TitleBarSetupAccess : StringId::TitleBarRecordButton));
            }
            setAccessible(recordButton_, tr(needsSetupAccess ? StringId::TitleBarSetupAccess : StringId::InspectorStartSystemAudioA11y));
            ToolTipService::SetToolTip(recordButton_, box_value(trH(needsSetupAccess ? StringId::TitleBarSetupAccessTooltip : StringId::TitleBarRecordTooltip)));
        }
        if (recordingOptionsBadge_) {
            const bool showDot = !active && (custodyAttention || storageWarningAttention_ || permissionMissing);
            recordingOptionsBadge_.Visibility(showDot ? Visibility::Visible : Visibility::Collapsed);
            if (showDot) {
                recordingOptionsBadge_.Background(themeBrush(needsSetupAccess ? L"GrafWarningButtonFgBrush" : L"GrafWarningBrush"));
            }
        }
        recordButton_.IsEnabled(canStartRecording() || needsSetupAccess);
        permissionButton_.Visibility(!active && permissionMissing ? Visibility::Visible : Visibility::Collapsed);
        custodyStatus_.Text(custodySummary);
        custodyStatus_.Foreground(themeBrush(custodyAttention ? L"GrafWarningBrush" : L"GrafMutedTextBrush"));
        if (active && !wasCaptureActive_) {
            wasCaptureActive_ = true;
            if (recordingFlyout_) recordingFlyout_.Hide();
            activePillNotice_.reset();
            micMute_.beginMonitoring(capture_->selectedMicrophone());
        } else if (!active && wasCaptureActive_) {
            wasCaptureActive_ = false;
            if (recordingFlyout_) recordingFlyout_.Hide();
            pendingPrivacyPause_ = false;
            pendingPrivacyResume_ = false;
            activePillNotice_.reset();
            if (micHotkey_) micHotkey_->deactivate();
            micMute_.endMonitoringAndRestore();
        }
        if (micHotkey_) {
            const bool allowHotkey = active &&
                snapshot.state != graf::windows::SessionState::stopping &&
                snapshot.state != graf::windows::SessionState::finalizing;
            micHotkey_->setRecordingActive(allowHotkey);
        }
        if (floatingPill_) {
            graf::windows::FloatingPillState pillState;
            pillState.state = snapshot.state;
            pillState.stopAvailable = snapshot.stopAvailable;
            pillState.privacyPending = capture_->privacyPending();
            pillState.elapsedSeconds = (active && recordingStartedAt_ != 0)
                ? (GetTickCount64() - recordingStartedAt_) / 1000 : 0;
            pillState.muteScope = micMute_.activeScope();
            pillState.hotkeyLabel = micHotkey_ ? micHotkey_->activeLabel() : L"";
            pillState.notice = activePillNotice_;
            pillState.canHideForSession = tray_ && tray_->available();
            pillState.sessionId = capture_->sessionId();
            floatingPill_->update(pillState);
        }
        const bool pillShowing = floatingPill_ && floatingPill_->visible();
        const bool pillHiddenWithTray = floatingPill_ && floatingPill_->hiddenForSession() && tray_ && tray_->available();
        const bool pillStopping = floatingPill_ &&
            (snapshot.state == graf::windows::SessionState::stopping ||
             snapshot.state == graf::windows::SessionState::finalizing);
        if (active && !pillShowing && !pillHiddenWithTray && !pillStopping && !recordingIndicatorAvailable() && !ensureRecordingIndicator()) {
            // A failed background surface must not hide the remaining native
            // Stop. Do not stop capture or activate the meeting's foreground.
            window_.AppWindow().Show(false);
            if (mainWindowHandle_ && IsIconic(mainWindowHandle_)) ShowWindow(mainWindowHandle_, SW_SHOWNOACTIVATE);
        }
        publishCaptureState();
        if (indicatorWindow_) {
            if (active && !pillShowing && !pillHiddenWithTray && !pillStopping && !indicatorWindow_.AppWindow().IsVisible()) indicatorWindow_.AppWindow().Show(false);
            else if ((!active || pillShowing || pillHiddenWithTray || pillStopping) && indicatorWindow_.AppWindow().IsVisible()) indicatorWindow_.AppWindow().Hide();
        }
        if (tray_) {
            tray_->setTheme(shellIsDark_);
            const auto upcoming = reminders_ ? reminders_->upcoming() : std::nullopt;
            const auto& zone = cabinet_ ? cabinet_->webView().preferredUserTimeZone() : std::string{};
            tray_->setCalendarState(reminders_ ? reminders_->upcomingRows(reminderWallTime(), zone) : std::nullopt,
                capture_->authGeneration(), cabinet_ ? cabinet_->webView().userTimeRevision() : 0,
                upcoming && upcoming->showUpcomingTime, upcoming && upcoming->showUpcomingTitle);
            std::vector<std::wstring> history;
            const auto& entries = capture_->notificationCard().history();
            for (const auto& entry : entries) {
                const auto instant = std::chrono::system_clock::to_time_t(entry.occurredAt);
                std::tm local{};
                wchar_t time[32]{};
                if (localtime_s(&local, &instant) == 0) std::wcsftime(time, 32, L"%H:%M", &local);
                history.push_back(std::wstring(time) + L" — " +
                    std::wstring(graf::windows::RecordingNoticePresenter::historyMessage(entry.kind)));
            }
            tray_->setNotificationState(capture_->notificationCard().visible(), std::move(history));
        }
        if (!tray_ || lastTrayAvailabilityCheck_ == 0 || now - lastTrayAvailabilityCheck_ >= 5000) {
            lastTrayAvailabilityCheck_ = now;
            refreshTrayAvailability();
        }
        stopButton_.Visibility(active ? Visibility::Visible : Visibility::Collapsed);
        if (meters_) {
            meters_.Visibility(active ? Visibility::Visible : Visibility::Collapsed);
            if (active) {
                const auto levels = capture_->audioLevels();
                updateMeter(microphoneMeter_, microphoneMeterFill_, paused || microphoneLost ? 0.0F : levels.microphone);
                updateMeter(systemRenderMeter_, systemRenderMeterFill_, levels.systemRender);
            } else {
                updateMeter(microphoneMeter_, microphoneMeterFill_, 0.0F);
                updateMeter(systemRenderMeter_, systemRenderMeterFill_, 0.0F);
            }
        }
        updateProblemBannerVisibility();
        if (!lastSettingsRefreshInitialized_ || lastSettingsRefreshActive_ != active ||
            lastSettingsRefreshStorageWarning_ != storageWarning ||
            lastSettingsRefreshCustodySummary_ != custodySummary) {
            const bool wasInitialized = lastSettingsRefreshInitialized_;
            lastSettingsRefreshInitialized_ = true;
            lastSettingsRefreshActive_ = active;
            lastSettingsRefreshStorageWarning_ = storageWarning;
            lastSettingsRefreshCustodySummary_ = custodySummary;
            if (wasInitialized && cabinet_) cabinet_->webView().refreshNativeSettings();
        }
    }

    static void updateMeter(Grid const& track, Border const& fill, float level) {
        if (!track || !fill) return;
        const auto bounded = std::max(0.0F, std::min(1.0F, level));
        fill.Width(track.ActualWidth() * bounded);
    }

    void updateMicrophoneChoices(bool notifyWeb = true) {
        std::string key = capture_->selectedMicrophone();
        for (const auto& input : capture_->microphones()) key += "\n" + input.stableId + "\n" + input.friendlyName;
        if (key == microphoneChoicesKey_ && microphonePicker_.Items().Size() != 0) return;
        updatingMicrophonePicker_ = true;
        microphonePicker_.Items().Clear();
        auto add = [this](std::wstring label, const std::string& identity) {
            ComboBoxItem item;
            item.Content(box_value(label));
            item.Tag(box_value(winrt::to_hstring(identity)));
            microphonePicker_.Items().Append(item);
        };
        add(tr(StringId::InspectorMicDefaultWindows), {});
        int selected = 0;
        for (const auto& input : capture_->microphones()) {
            add(deviceDisplayName(input.friendlyName), input.stableId);
            if (input.stableId == capture_->selectedMicrophone()) selected = static_cast<int>(microphonePicker_.Items().Size()) - 1;
        }
        if (!capture_->selectedMicrophone().empty() && selected == 0) {
            add(tr(StringId::InspectorMicSelectedUnavailable), capture_->selectedMicrophone());
            selected = static_cast<int>(microphonePicker_.Items().Size()) - 1;
        }
        microphonePicker_.SelectedIndex(selected);
        microphoneChoicesKey_ = std::move(key);
        updatingMicrophonePicker_ = false;
        if (notifyWeb && cabinet_) cabinet_->webView().refreshNativeSettings();
    }

    std::filesystem::path onboardingFlagsPath() const {
        const auto dir = localAppData();
        if (dir.empty()) return {};
        return dir / "GRAF" / "onboarding.v1.json";
    }

    void loadOnboardingFlags() {
        try {
            const auto path = onboardingFlagsPath();
            if (path.empty() || !std::filesystem::exists(path)) return;
            std::ifstream input(path, std::ios::binary);
            if (!input) return;
            std::string raw(4096, '\0');
            input.read(raw.data(), static_cast<std::streamsize>(raw.size()));
            raw.resize(static_cast<std::size_t>(input.gcount()));
            onboardingFlags_ = graf::windows::WindowsOnboardingState::parseFlags(raw);
        } catch (...) {
        }
    }

    void saveOnboardingFlags() {
        try {
            const auto path = onboardingFlagsPath();
            if (path.empty()) return;
            std::error_code ec;
            std::filesystem::create_directories(path.parent_path(), ec);
            (void)graf::windows::AtomicFileStore::write(
                path,
                graf::windows::WindowsOnboardingState::serializeFlags(onboardingFlags_),
                16384);
        } catch (...) {
        }
    }

    void detectAppDisplayName() {
        try {
            const auto name = winrt::Windows::ApplicationModel::Package::Current().DisplayName();
            if (!name.empty()) {
                appDisplayName_ = std::wstring(name.c_str());
                return;
            }
        } catch (...) {
        }
        appDisplayName_ = L"GRAF";
    }

    void publishOnboardingBridgeState(bool force) {
        if (!cabinet_ || !capture_) return;
        const bool micGranted = capture_->microphonePermissionGranted();
        const bool ready = capture_->recordingReady();
        const std::string payload = graf::windows::WindowsOnboardingState::readinessBridgeJson(
            ready,
            micGranted,
            startupTaskEnabled_,
            winrt::to_string(appDisplayName_));
        if (!force && payload == lastPublishedOnboardingJson_) return;
        lastPublishedOnboardingJson_ = payload;
        cabinet_->webView().publishOnboardingState(payload);
    }

    void maybeAutoOpenOnboarding() {
        if (onboardingAutoOpened_ || onboardingFlags_.completed || onboardingFlags_.deferred) return;
        onboardingAutoOpened_ = true;
        openOnboardingWizard(onboardingFlags_.resumeStep);
    }

    void maybeShowFirstHideToTrayHint() {
        if (onboardingFlags_.firstCloseHintSeen || !capture_) return;
        onboardingFlags_.firstCloseHintSeen = true;
        saveOnboardingFlags();
        const auto now = std::chrono::steady_clock::now();
        graf::windows::NoticeContent content{
            graf::windows::NoticeKind::preview,
            "onboarding-first-hide-tray",
            tr(StringId::FirstHideTrayTitle),
            tr(StringId::FirstHideTrayBody),
            {{tr(StringId::CommonOpenGraf), graf::windows::NoticeAction::openRecording}}
        };
        (void)capture_->notificationCard().present(
            std::move(content),
            now,
            now + std::chrono::seconds(8),
            [this](graf::windows::NoticeAction) { openMainWindow(); },
            {});
    }

    void handleOnboardingBridgeAction(const std::string& action) {
        if (shuttingDown_ || exitRequested_) return;
        if (action == "openPermissionSetup" || action == "openAudioTest" || action == "openWizard") {
            openOnboardingWizard(graf::windows::WindowsOnboardingStep::sound);
            if (action == "openAudioTest" && capture_ && capture_->microphonePermissionGranted()) {
                startOnboardingSoundTest();
            }
        } else if (action == "startManualRecording") {
            recordCapture();
        }
    }

    void handleDesktopAuthRequest(const graf::windows::WebView2Host::DesktopAuthRequest& request) {
        if (shuttingDown_ || exitRequested_ || !cabinet_) return;
        if (request.action == "cancelBrowserOAuth") {
            pendingBrowserAuthVerifier_.clear();
            return;
        }
        if (request.action == "startBrowserOAuth") {
            const auto origin = cabinet_->webView().routePolicy().trustedOrigin();
            const auto started = graf::windows::WindowsOnboardingState::prepareBrowserAuth(
                origin, request.provider, request.authProvider, "grafrec");
            if (started.browserUrl.empty() || started.codeVerifier.empty()) {
                cabinet_->webView().notifyDesktopAuthError(trUtf8(StringId::DesktopAuthPrepareFailed));
                return;
            }
            pendingBrowserAuthVerifier_ = started.codeVerifier;
            ShellExecuteW(
                nullptr,
                L"open",
                winrt::to_hstring(started.browserUrl).c_str(),
                nullptr,
                nullptr,
                SW_SHOWNORMAL);
            return;
        }
        if (request.action == "submitManualCode") {
            if (pendingBrowserAuthVerifier_.empty()) {
                cabinet_->webView().notifyDesktopAuthError(trUtf8(StringId::DesktopAuthClickBrowserFirst));
                return;
            }
            const auto normalized = graf::windows::WindowsOnboardingState::normalizeManualCode(request.manualCode);
            if (!normalized) {
                cabinet_->webView().notifyDesktopAuthError(trUtf8(StringId::DesktopAuthEnterSixDigits));
                return;
            }
            startDesktopAuthExchange({}, *normalized);
        }
    }

    void startDesktopAuthExchange(std::string code, std::string manualCode) {
        if (authExchangeFuture_.valid() || !cabinet_ || pendingBrowserAuthVerifier_.empty()) return;
        const auto origin = cabinet_->webView().routePolicy().trustedOrigin();
        const auto verifier = pendingBrowserAuthVerifier_;
        std::packaged_task<graf::windows::DesktopHttpTransport::DesktopAuthExchangeResult()> task(
            [origin, code = std::move(code), verifier, manualCode = std::move(manualCode)] {
                return graf::windows::DesktopHttpTransport::exchangeDesktopAuthCode(
                    origin, code, verifier, manualCode);
            });
        try {
            auto future = task.get_future();
            std::thread(std::move(task)).detach();
            authExchangeFuture_ = std::move(future);
        } catch (...) {
            cabinet_->webView().notifyDesktopAuthError(trUtf8(StringId::DesktopAuthSendCodeFailed));
        }
    }

    void pollDesktopAuthExchange() {
        if (!authExchangeFuture_.valid() ||
            authExchangeFuture_.wait_for(std::chrono::seconds(0)) != std::future_status::ready) {
            return;
        }
        graf::windows::DesktopHttpTransport::DesktopAuthExchangeResult result;
        try {
            result = authExchangeFuture_.get();
        } catch (...) {
            result.error = trUtf8(StringId::DesktopAuthConfirmFailed);
        }
        if (!cabinet_) return;
        if (!result.ok) {
            cabinet_->webView().notifyDesktopAuthError(result.error);
            return;
        }
        pendingBrowserAuthVerifier_.clear();
        cabinet_->webView().hideDesktopAuthWaiting();
        const auto alive = alive_;
        const auto token = result.sessionToken;
        cabinet_->webView().installAuthSessionCookie(
            result.cookieName,
            result.sessionToken,
            result.expiresAtUnix,
            [this, alive, token] {
                if (!alive->load() || shuttingDown_ || exitRequested_ || !cabinet_) return;
                receiveAuthSession(token, true);
                openMainWindow();
                (void)cabinet_->openCabinet();
            });
    }

    void queryStartupTaskState() {
        const auto alive = alive_;
        const auto dispatcher = root_ ? root_.DispatcherQueue() : nullptr;
        try {
            winrt::Windows::ApplicationModel::StartupTask::GetAsync(L"GrafAutoStart").Completed(
                [this, alive, dispatcher](auto const& op, auto const status) {
                    if (!dispatcher || status != winrt::Windows::Foundation::AsyncStatus::Completed) return;
                    bool enabled = false;
                    std::wstring note;
                    try {
                        const auto task = op.GetResults();
                        using State = winrt::Windows::ApplicationModel::StartupTaskState;
                        const auto state = task.State();
                        enabled = state == State::Enabled || state == State::EnabledByPolicy;
                        if (state == State::DisabledByUser) {
                            note = tr(StringId::OnboardingStartupDisabledUser);
                        } else if (state == State::DisabledByPolicy) {
                            note = tr(StringId::OnboardingStartupDisabledPolicy);
                        }
                    } catch (...) {
                        return;
                    }
                    dispatcher.TryEnqueue([this, alive, enabled, note = std::move(note)] {
                        if (!alive->load() || shuttingDown_) return;
                        startupTaskEnabled_ = enabled;
                        startupTaskStatusNote_ = note;
                        if (onboardingAutoStartToggle_) {
                            updatingOnboardingControls_ = true;
                            onboardingAutoStartToggle_.IsChecked(enabled);
                            updatingOnboardingControls_ = false;
                        }
                        refreshOnboardingOverlay();
                        publishOnboardingBridgeState(false);
                    });
                });
        } catch (...) {
        }
    }

    void setStartupTaskEnabled(bool wantEnabled) {
        const auto alive = alive_;
        const auto dispatcher = root_ ? root_.DispatcherQueue() : nullptr;
        try {
            winrt::Windows::ApplicationModel::StartupTask::GetAsync(L"GrafAutoStart").Completed(
                [this, alive, dispatcher, wantEnabled](auto const& op, auto const status) {
                    if (!dispatcher || status != winrt::Windows::Foundation::AsyncStatus::Completed) return;
                    try {
                        auto task = op.GetResults();
                        if (wantEnabled) {
                            task.RequestEnableAsync().Completed(
                                [this, alive, dispatcher](auto const& reqOp, auto const reqStatus) {
                                    if (!dispatcher || reqStatus != winrt::Windows::Foundation::AsyncStatus::Completed) return;
                                    bool enabled = false;
                                    std::wstring note;
                                    try {
                                        using State = winrt::Windows::ApplicationModel::StartupTaskState;
                                        const auto state = reqOp.GetResults();
                                        enabled = state == State::Enabled || state == State::EnabledByPolicy;
                                        if (state == State::DisabledByUser) {
                                            note = tr(StringId::OnboardingStartupEnableInTaskManager);
                                        }
                                    } catch (...) {}
                                    dispatcher.TryEnqueue([this, alive, enabled, note = std::move(note)] {
                                        if (!alive->load() || shuttingDown_) return;
                                        startupTaskEnabled_ = enabled;
                                        startupTaskStatusNote_ = note;
                                        if (onboardingAutoStartToggle_) {
                                            updatingOnboardingControls_ = true;
                                            onboardingAutoStartToggle_.IsChecked(enabled);
                                            updatingOnboardingControls_ = false;
                                        }
                                        refreshOnboardingOverlay();
                                        publishOnboardingBridgeState(false);
                                    });
                                });
                        } else {
                            task.Disable();
                            dispatcher.TryEnqueue([this, alive] {
                                if (!alive->load() || shuttingDown_) return;
                                startupTaskEnabled_ = false;
                                startupTaskStatusNote_.clear();
                                refreshOnboardingOverlay();
                                publishOnboardingBridgeState(false);
                            });
                        }
                    } catch (...) {
                    }
                });
        } catch (...) {
        }
    }

    void startOnboardingSoundTest() {
        stopOnboardingSoundTest();
        if (!capture_ || capture_->indicator().visible) return;
        graf::windows::WasapiEndpointEnumerator enumerator;
        const auto endpoints = enumerator.snapshot();
        graf::windows::WasapiEndpointSnapshot render;
        graf::windows::WasapiEndpointSnapshot mic;
        if (endpoints.ok()) {
            for (const auto& ep : endpoints.endpoints) {
                if (ep.flow == graf::windows::WasapiDataFlow::render && ep.isDefault) render = ep;
                if (graf::windows::WasapiEndpointEnumerator::isAllowedMicrophone(ep)) {
                    if (capture_->selectedMicrophone().empty()
                        ? (mic.stableId.empty() || (!mic.isDefault && ep.isDefault))
                        : ep.stableId == capture_->selectedMicrophone()) {
                        mic = ep;
                    }
                }
            }
        }
        onboardingSoundTestLevels_->mic.store(0.0F, std::memory_order_relaxed);
        onboardingSoundTestLevels_->render.store(0.0F, std::memory_order_relaxed);
        onboardingSoundTestLevels_->micDetected.store(false, std::memory_order_relaxed);
        onboardingSoundTestLevels_->renderDetected.store(false, std::memory_order_relaxed);
        const auto levels = onboardingSoundTestLevels_;
        if (!mic.stableId.empty() && capture_->microphonePermissionGranted()) {
            onboardingMicTestWorker_ = std::make_unique<graf::windows::WasapiCaptureWorker>(mic, false);
            (void)onboardingMicTestWorker_->start([levels](graf::windows::AudioBatch batch) {
                const float level = graf::windows::native_capture_detail::rmsLevel(batch.samples);
                levels->mic.store(level, std::memory_order_relaxed);
                if (level > 0.015F) levels->micDetected.store(true, std::memory_order_relaxed);
                return true;
            });
        }
        if (!render.stableId.empty()) {
            onboardingRenderTestWorker_ = std::make_unique<graf::windows::WasapiCaptureWorker>(render, true);
            (void)onboardingRenderTestWorker_->start([levels](graf::windows::AudioBatch batch) {
                const float level = graf::windows::native_capture_detail::rmsLevel(batch.samples);
                levels->render.store(level, std::memory_order_relaxed);
                if (level > 0.005F) levels->renderDetected.store(true, std::memory_order_relaxed);
                return true;
            });
        }
        onboardingSoundTestActive_ = true;
        onboardingSoundTestBeepPending_ = true;
        onboardingSoundTestStartedAt_ = GetTickCount64();
        refreshOnboardingOverlay();
    }

    void stopOnboardingSoundTest() noexcept {
        onboardingSoundTestActive_ = false;
        onboardingSoundTestBeepPending_ = false;
        onboardingSoundTestStartedAt_ = 0;
        auto micWorker = std::move(onboardingMicTestWorker_);
        auto renderWorker = std::move(onboardingRenderTestWorker_);
        if (micWorker) micWorker->stop();
        if (renderWorker) renderWorker->stop();
        if (micWorker || renderWorker) {
            try {
                // Join and release WASAPI test workers off the WinUI 3 UI thread
                // so slow audio drivers never stall window interaction.
                std::thread([m = std::move(micWorker), r = std::move(renderWorker)]() mutable {
                    m.reset();
                    r.reset();
                }).detach();
            } catch (...) {
                micWorker.reset();
                renderWorker.reset();
            }
        }
        onboardingSoundTestLevels_->mic.store(0.0F, std::memory_order_relaxed);
        onboardingSoundTestLevels_->render.store(0.0F, std::memory_order_relaxed);
    }

    void openOnboardingWizard(graf::windows::WindowsOnboardingStep step) {
        if (!onboardingOverlay_ || shuttingDown_ || exitRequested_) return;
        onboardingStep_ = step;
        onboardingFlags_.resumeStep = step;
        if (onboardingAutoRecordPicker_) {
            const auto bulk = automaticPolicy_.settings().bulkPreference;
            updatingOnboardingControls_ = true;
            onboardingAutoRecordPicker_.SelectedIndex(
                bulk == graf::windows::AutomaticRecordingPreference::always ? 1
                : bulk == graf::windows::AutomaticRecordingPreference::never ? 2 : 0);
            updatingOnboardingControls_ = false;
        }
        onboardingOverlay_.Visibility(Visibility::Visible);
        refreshOnboardingOverlay();
    }

    void closeOnboardingWizard(bool markCompleted, bool markDeferred) {
        stopOnboardingSoundTest();
        permissionCompanion_.close();
        if (markCompleted) onboardingFlags_.completed = true;
        if (markDeferred) onboardingFlags_.deferred = true;
        saveOnboardingFlags();
        if (onboardingOverlay_) onboardingOverlay_.Visibility(Visibility::Collapsed);
        publishOnboardingBridgeState(true);
    }

    void openWindowsMicrophoneSettingsWithCompanion() {
        ShellExecuteW(nullptr, L"open", L"ms-settings:privacy-microphone", nullptr, nullptr, SW_SHOWNORMAL);
        permissionCompanion_.show(
            {appDisplayName_, capture_ && capture_->microphonePermissionGranted(), shellIsDark_},
            [] { ShellExecuteW(nullptr, L"open", L"ms-settings:privacy-microphone", nullptr, nullptr, SW_SHOWNORMAL); },
            [] {},
            [this] {
                if (shuttingDown_ || exitRequested_) return;
                openMainWindow();
                if (capture_) capture_->refreshReadiness();
                refreshOnboardingOverlay();
            });
    }

    void buildOnboardingOverlay() {
        onboardingOverlay_ = Grid();
        onboardingOverlay_.Background(themeBrush(L"ApplicationPageBackgroundThemeBrush"));
        onboardingOverlay_.Visibility(Visibility::Collapsed);
        onboardingOverlay_.RequestedTheme(shellIsDark_ ? ElementTheme::Dark : ElementTheme::Light);

        auto modalContent = StackPanel();
        modalContent.Spacing(14);

        auto topRow = Grid();
        topRow.ColumnDefinitions().Append(ColumnDefinition());
        auto closeCol = ColumnDefinition();
        closeCol.Width(GridLength{0, GridUnitType::Auto});
        topRow.ColumnDefinitions().Append(closeCol);

        onboardingStepBadge_ = TextBlock();
        styleText(onboardingStepBadge_, 12, FontWeights::Normal(), true);
        onboardingStepBadge_.VerticalAlignment(VerticalAlignment::Center);
        Grid::SetColumn(onboardingStepBadge_, 0);
        topRow.Children().Append(onboardingStepBadge_);

        onboardingLaterBtn_ = styledButton(tr(StringId::CommonLater));
        onboardingLaterBtn_.Click([this](auto const&, auto const&) {
            closeOnboardingWizard(false, true);
        });
        Grid::SetColumn(onboardingLaterBtn_, 1);
        topRow.Children().Append(onboardingLaterBtn_);
        modalContent.Children().Append(topRow);

        onboardingTitle_ = TextBlock();
        styleText(onboardingTitle_, 18, FontWeights::SemiBold());
        onboardingTitle_.TextWrapping(TextWrapping::Wrap);
        modalContent.Children().Append(onboardingTitle_);

        onboardingSubtitle_ = TextBlock();
        styleText(onboardingSubtitle_, 13, FontWeights::Normal(), true);
        onboardingSubtitle_.TextWrapping(TextWrapping::Wrap);
        modalContent.Children().Append(onboardingSubtitle_);

        // Step 1: Sound & Microphone Permission + Live Check
        onboardingSoundPanel_ = StackPanel();
        onboardingSoundPanel_.Spacing(10);
        onboardingMicStatusText_ = TextBlock();
        styleText(onboardingMicStatusText_, 13, FontWeights::SemiBold());
        onboardingMicStatusText_.TextWrapping(TextWrapping::Wrap);
        onboardingSoundPanel_.Children().Append(onboardingMicStatusText_);

        onboardingMicGuideText_ = TextBlock();
        styleText(onboardingMicGuideText_, 12, FontWeights::Normal(), true);
        onboardingMicGuideText_.TextWrapping(TextWrapping::Wrap);
        onboardingSoundPanel_.Children().Append(onboardingMicGuideText_);

        onboardingSoundTestMeter_ = Grid();
        onboardingSoundTestMeter_.Height(6);
        onboardingSoundTestMeter_.CornerRadius(CornerRadius{3, 3, 3, 3});
        onboardingSoundTestMeter_.Background(themeBrush(L"ControlFillColorSecondaryBrush"));
        onboardingSoundTestMeterFill_ = Border();
        onboardingSoundTestMeterFill_.HorizontalAlignment(HorizontalAlignment::Left);
        onboardingSoundTestMeterFill_.Height(6);
        onboardingSoundTestMeterFill_.CornerRadius(CornerRadius{3, 3, 3, 3});
        onboardingSoundTestMeterFill_.Width(0);
        onboardingSoundTestMeterFill_.Background(themeBrush(L"AccentFillColorDefaultBrush"));
        onboardingSoundTestMeter_.Children().Append(onboardingSoundTestMeterFill_);
        onboardingSoundPanel_.Children().Append(onboardingSoundTestMeter_);

        onboardingSoundTestStatus_ = TextBlock();
        styleText(onboardingSoundTestStatus_, 12, FontWeights::Normal(), true);
        onboardingSoundTestStatus_.TextWrapping(TextWrapping::Wrap);
        onboardingSoundPanel_.Children().Append(onboardingSoundTestStatus_);

        auto micActions = StackPanel();
        micActions.Orientation(Orientation::Horizontal);
        micActions.Spacing(8);
        onboardingOpenMicSettingsBtn_ = styledButton(tr(StringId::CompanionOpenSettingsButton), true);
        onboardingOpenMicSettingsBtn_.Click([this](auto const&, auto const&) { openWindowsMicrophoneSettingsWithCompanion(); });
        micActions.Children().Append(onboardingOpenMicSettingsBtn_);

        onboardingSoundTestBtn_ = styledButton(tr(StringId::OnboardingTestSoundButton));
        onboardingSoundTestBtn_.Click([this](auto const&, auto const&) {
            if (onboardingSoundTestActive_) {
                stopOnboardingSoundTest();
                refreshOnboardingOverlay();
            } else {
                startOnboardingSoundTest();
            }
        });
        micActions.Children().Append(onboardingSoundTestBtn_);
        onboardingSoundPanel_.Children().Append(micActions);

        onboardingSystemOnlyToggle_ = CheckBox();
        onboardingSystemOnlyToggle_.Content(box_value(trH(StringId::OnboardingSystemOnlyToggle)));
        onboardingSystemOnlyToggle_.Visibility(Visibility::Collapsed);
        const auto onSystemOnlyChanged = [this](auto const&, auto const&) {
            if (updatingOnboardingControls_ || !capture_) return;
            const auto checked = onboardingSystemOnlyToggle_.IsChecked();
            const bool allow = checked && checked.Value();
            onboardingFlags_.allowSystemAudioOnly = allow;
            saveOnboardingFlags();
            capture_->setAllowSystemAudioOnly(allow);
            refreshOnboardingOverlay();
        };
        onboardingSystemOnlyToggle_.Checked(onSystemOnlyChanged);
        onboardingSystemOnlyToggle_.Unchecked(onSystemOnlyChanged);
        onboardingSoundPanel_.Children().Append(onboardingSystemOnlyToggle_);
        onboardingSoundCard_ = card(onboardingSoundPanel_, 14);
        modalContent.Children().Append(onboardingSoundCard_);

        // Step 2: Auto-record + Launch at Login
        onboardingWorkflowPanel_ = StackPanel();
        onboardingWorkflowPanel_.Spacing(12);
        onboardingWorkflowPanel_.Visibility(Visibility::Collapsed);

        onboardingAutoRecordPicker_ = ComboBox();
        onboardingAutoRecordPicker_.Header(box_value(trH(StringId::OnboardingRecordingModeHeader)));
        onboardingAutoRecordPicker_.HorizontalAlignment(HorizontalAlignment::Stretch);
        onboardingAutoRecordPicker_.Items().Append(box_value(trH(StringId::OnboardingModeAskDefault)));
        onboardingAutoRecordPicker_.Items().Append(box_value(trH(StringId::OnboardingModeAuto)));
        onboardingAutoRecordPicker_.Items().Append(box_value(trH(StringId::OnboardingModeManual)));
        onboardingAutoRecordPicker_.SelectedIndex(0);
        onboardingAutoRecordPicker_.SelectionChanged([this](auto const&, auto const&) {
            if (updatingOnboardingControls_) return;
            const int idx = onboardingAutoRecordPicker_.SelectedIndex();
            const auto pref = idx == 1 ? graf::windows::AutomaticRecordingPreference::always
                : idx == 2 ? graf::windows::AutomaticRecordingPreference::never
                : graf::windows::AutomaticRecordingPreference::ask;
            (void)automaticPolicy_.setAllPreferences(pref);
            refreshAutomaticSettings();
        });
        onboardingWorkflowPanel_.Children().Append(onboardingAutoRecordPicker_);

        onboardingAutoStartToggle_ = CheckBox();
        onboardingAutoStartToggle_.Content(box_value(trH(StringId::OnboardingAutoStartToggle)));
        const auto onAutoStartChanged = [this](auto const&, auto const&) {
            if (updatingOnboardingControls_) return;
            const auto checked = onboardingAutoStartToggle_.IsChecked();
            setStartupTaskEnabled(checked && checked.Value());
        };
        onboardingAutoStartToggle_.Checked(onAutoStartChanged);
        onboardingAutoStartToggle_.Unchecked(onAutoStartChanged);
        onboardingWorkflowPanel_.Children().Append(onboardingAutoStartToggle_);

        onboardingStartupNote_ = TextBlock();
        styleText(onboardingStartupNote_, 12, FontWeights::Normal(), true);
        onboardingStartupNote_.TextWrapping(TextWrapping::Wrap);
        onboardingWorkflowPanel_.Children().Append(onboardingStartupNote_);

        onboardingWorkflowCard_ = card(onboardingWorkflowPanel_, 14);
        onboardingWorkflowCard_.Visibility(Visibility::Collapsed);
        modalContent.Children().Append(onboardingWorkflowCard_);

        // Step 3: Calendar & Start (merged with Finish)
        onboardingCalendarPanel_ = StackPanel();
        onboardingCalendarPanel_.Spacing(10);
        onboardingConnectCalendarBtn_ = styledButton(tr(StringId::OnboardingConnectCalendarButton));
        onboardingConnectCalendarBtn_.HorizontalAlignment(HorizontalAlignment::Stretch);
        onboardingConnectCalendarBtn_.Click([this](auto const&, auto const&) {
            closeOnboardingWizard(true, false);
            if (cabinet_) {
                (void)cabinet_->open(cabinet_->webView().routePolicy().trustedOrigin() + "/desktop/settings/integrations/calendar");
            }
        });
        onboardingCalendarPanel_.Children().Append(onboardingConnectCalendarBtn_);
        onboardingTrialNote_ = TextBlock();
        onboardingTrialNote_.Text(trH(StringId::OnboardingTrialNote));
        styleText(onboardingTrialNote_, 12, FontWeights::Normal(), true);
        onboardingTrialNote_.TextWrapping(TextWrapping::Wrap);
        onboardingCalendarPanel_.Children().Append(onboardingTrialNote_);
        onboardingCalendarCard_ = card(onboardingCalendarPanel_, 14);
        onboardingCalendarCard_.Visibility(Visibility::Collapsed);
        modalContent.Children().Append(onboardingCalendarCard_);

        // Footer Navigation
        auto footer = Grid();
        auto leftCol = ColumnDefinition();
        leftCol.Width(GridLengthHelper::Auto());
        footer.ColumnDefinitions().Append(leftCol);
        auto spacerCol = ColumnDefinition();
        spacerCol.Width(GridLengthHelper::FromValueAndType(1.0, GridUnitType::Star));
        footer.ColumnDefinitions().Append(spacerCol);
        auto rightCol = ColumnDefinition();
        rightCol.Width(GridLengthHelper::Auto());
        footer.ColumnDefinitions().Append(rightCol);
        onboardingBackBtn_ = styledButton(tr(StringId::CommonBack));
        onboardingBackBtn_.Click([this](auto const&, auto const&) {
            stopOnboardingSoundTest();
            const int cur = static_cast<int>(onboardingStep_);
            if (cur > 0) {
                onboardingStep_ = static_cast<graf::windows::WindowsOnboardingStep>(cur - 1);
                refreshOnboardingOverlay();
            }
        });
        Grid::SetColumn(onboardingBackBtn_, 0);
        footer.Children().Append(onboardingBackBtn_);

        auto footerRight = StackPanel();
        footerRight.Orientation(Orientation::Horizontal);
        footerRight.Spacing(8);
        onboardingOpenDemoBtn_ = styledButton(tr(StringId::OnboardingOpenDemoButton));
        onboardingOpenDemoBtn_.Visibility(Visibility::Collapsed);
        onboardingOpenDemoBtn_.Click([this](auto const&, auto const&) {
            closeOnboardingWizard(true, false);
            if (cabinet_) {
                (void)cabinet_->open(cabinet_->webView().routePolicy().trustedOrigin() + "/desktop/meetings/demo");
            }
        });
        onboardingNextBtn_ = styledButton(tr(StringId::OnboardingNextButton), true);
        onboardingNextBtn_.Click([this](auto const&, auto const&) {
            stopOnboardingSoundTest();
            const int cur = static_cast<int>(onboardingStep_);
            if (cur < static_cast<int>(graf::windows::WindowsOnboardingStep::calendar)) {
                onboardingStep_ = static_cast<graf::windows::WindowsOnboardingStep>(cur + 1);
                onboardingFlags_.resumeStep = onboardingStep_;
                saveOnboardingFlags();
                refreshOnboardingOverlay();
            } else {
                closeOnboardingWizard(true, false);
            }
        });
        footerRight.Children().Append(onboardingOpenDemoBtn_);
        footerRight.Children().Append(onboardingNextBtn_);
        Grid::SetColumn(footerRight, 2);
        footer.Children().Append(footerRight);
        modalContent.Children().Append(footer);

        auto modalScroll = ScrollViewer();
        modalScroll.VerticalScrollBarVisibility(ScrollBarVisibility::Auto);
        modalScroll.HorizontalScrollBarVisibility(ScrollBarVisibility::Disabled);
        modalScroll.MaxHeight(580);
        modalScroll.Content(modalContent);

        auto modalFrame = card(modalScroll, 24);
        modalFrame.MaxWidth(520);
        modalFrame.MinWidth(420);
        modalFrame.Margin(Thickness{24, 24, 24, 24});
        modalFrame.HorizontalAlignment(HorizontalAlignment::Center);
        modalFrame.VerticalAlignment(VerticalAlignment::Center);
        onboardingOverlay_.Children().Append(modalFrame);
    }

    void refreshOnboardingOverlay() {
        if (!onboardingOverlay_ || onboardingOverlay_.Visibility() != Visibility::Visible || !capture_) return;

        if (onboardingSoundTestActive_) {
            const auto elapsedMs = GetTickCount64() - onboardingSoundTestStartedAt_;
            if (onboardingSoundTestBeepPending_ && elapsedMs >= 250) {
                onboardingSoundTestBeepPending_ = false;
                MessageBeep(MB_OK);
            }
            if (elapsedMs >= 10000) {
                stopOnboardingSoundTest();
            }
        }

        const bool isSound = onboardingStep_ == graf::windows::WindowsOnboardingStep::sound;
        const bool isWorkflow = onboardingStep_ == graf::windows::WindowsOnboardingStep::workflow;
        const bool isCalendar = onboardingStep_ == graf::windows::WindowsOnboardingStep::calendar;

        onboardingSoundPanel_.Visibility(isSound ? Visibility::Visible : Visibility::Collapsed);
        onboardingSoundCard_.Visibility(isSound ? Visibility::Visible : Visibility::Collapsed);
        onboardingWorkflowPanel_.Visibility(isWorkflow ? Visibility::Visible : Visibility::Collapsed);
        onboardingWorkflowCard_.Visibility(isWorkflow ? Visibility::Visible : Visibility::Collapsed);
        onboardingCalendarCard_.Visibility(isCalendar ? Visibility::Visible : Visibility::Collapsed);

        if (isSound) {
            onboardingStepBadge_.Text(trH(StringId::OnboardingStep1Of3));
            const bool micGranted = capture_->microphonePermissionGranted();
            const bool hasMic = capture_->hasPhysicalMicrophone();
            onboardingTitle_.Text(trH(micGranted ? StringId::OnboardingTitleSoundCheck : StringId::OnboardingTitleMicAccess));
            onboardingSubtitle_.Text(trH(micGranted ? StringId::OnboardingSubtitleSoundCheck : StringId::OnboardingSubtitleMicAccess));
            onboardingMicStatusText_.Text(trH(micGranted ? StringId::OnboardingMicReady : StringId::OnboardingMicEnableHint));
            onboardingMicGuideText_.Text(winrt::to_hstring(
                graf::windows::WindowsOnboardingState::formatMicrophoneGuide(winrt::to_string(appDisplayName_))));
            onboardingMicGuideText_.Visibility(micGranted ? Visibility::Collapsed : Visibility::Visible);
            if (onboardingOpenMicSettingsBtn_) {
                onboardingOpenMicSettingsBtn_.Visibility(micGranted ? Visibility::Collapsed : Visibility::Visible);
            }

            onboardingSystemOnlyToggle_.Visibility(
                (!hasMic || !micGranted || capture_->allowSystemAudioOnly())
                    ? Visibility::Visible
                    : Visibility::Collapsed);
            updatingOnboardingControls_ = true;
            onboardingSystemOnlyToggle_.IsChecked(capture_->allowSystemAudioOnly());
            updatingOnboardingControls_ = false;

            onboardingSoundTestBtn_.Content(box_value(
                trH(onboardingSoundTestActive_ ? StringId::CommonStop : StringId::OnboardingTestSoundButton)));
            if (onboardingSoundTestActive_) {
                const float level = std::max(
                    onboardingSoundTestLevels_->mic.load(std::memory_order_relaxed),
                    onboardingSoundTestLevels_->render.load(std::memory_order_relaxed));
                updateMeter(onboardingSoundTestMeter_, onboardingSoundTestMeterFill_, std::min(1.0F, level * 4.0F));
                onboardingSoundTestStatus_.Text(trH(StringId::OnboardingSpeakFewWords));
            } else {
                updateMeter(onboardingSoundTestMeter_, onboardingSoundTestMeterFill_, 0.0F);
                const bool micHeard = onboardingSoundTestLevels_->micDetected.load(std::memory_order_relaxed);
                const bool renderHeard = onboardingSoundTestLevels_->renderDetected.load(std::memory_order_relaxed);
                if (micHeard || renderHeard) {
                    onboardingSoundTestStatus_.Text(trH(StringId::OnboardingSoundWorking));
                } else {
                    onboardingSoundTestStatus_.Text(trH(StringId::OnboardingSystemAudioWorksDefault));
                }
            }
            onboardingNextBtn_.Content(box_value(trH(StringId::OnboardingNextButton)));
        } else if (isWorkflow) {
            onboardingStepBadge_.Text(trH(StringId::OnboardingStep2Of3));
            onboardingTitle_.Text(trH(StringId::OnboardingTitleWorkflow));
            onboardingSubtitle_.Text(trH(StringId::OnboardingSubtitleWorkflow));
            onboardingStartupNote_.Text(startupTaskStatusNote_);
            onboardingStartupNote_.Visibility(startupTaskStatusNote_.empty() ? Visibility::Collapsed : Visibility::Visible);
            onboardingNextBtn_.Content(box_value(trH(StringId::OnboardingNextButton)));
        } else {
            onboardingStepBadge_.Text(trH(StringId::OnboardingStep3Of3));
            onboardingTitle_.Text(trH(StringId::OnboardingTitleCalendar));
            onboardingSubtitle_.Text(trH(StringId::OnboardingSubtitleCalendar));
            onboardingNextBtn_.Content(box_value(trH(StringId::OnboardingFinishButton)));
        }

        onboardingBackBtn_.Visibility(isSound ? Visibility::Collapsed : Visibility::Visible);
        if (onboardingOpenDemoBtn_) {
            onboardingOpenDemoBtn_.Visibility(isCalendar ? Visibility::Visible : Visibility::Collapsed);
        }
    }

    Window window_{nullptr};
    Window indicatorWindow_{nullptr};
    TextBlock indicatorText_{nullptr};
    Button indicatorStop_{nullptr};
    winrt::Microsoft::UI::Xaml::XamlTypeInfo::XamlControlsXamlMetaDataProvider xamlMetadata_;
    Grid root_{nullptr};
    Grid titleBar_{nullptr};
    Border titleBarDrag_{nullptr};
    ColumnDefinition titleBarRightInset_{nullptr};
    Border problemBanner_{nullptr};
    FontIcon problemBannerIcon_{nullptr};
    Button problemBannerDismissButton_{nullptr};
    Button problemAttentionButton_{nullptr};
    StackPanel idleRecordingControls_{nullptr};
    FontIcon recordButtonIcon_{nullptr};
    TextBlock recordButtonLabel_{nullptr};
    Border splitDivider_{nullptr};
    Border splitLine_{nullptr};
    Button recordingOptionsButton_{nullptr};
    Border recordingOptionsBadge_{nullptr};
    bool lastRecordNeedsPermissionInitialized_ = false;
    bool lastRecordNeedsPermission_ = false;
    Border recordingCapsule_{nullptr};
    Button recordingCapsuleStatusButton_{nullptr};
    ProgressRing recordingProgressRing_{nullptr};
    Border recordingStatusDot_{nullptr};
    TextBlock recordingStripText_{nullptr};
    Flyout recordingFlyout_{nullptr};
    StackPanel recordingFlyoutContent_{nullptr};
    Grid content_{nullptr};
    Grid meetingsSurface_{nullptr};
    WebView2 webView_{nullptr};
    Button backButton_{nullptr};
    Button forwardButton_{nullptr};
    Button reloadButton_{nullptr};
    Button meetingsButton_{nullptr};
    Button zoomOutButton_{nullptr};
    Button zoomResetButton_{nullptr};
    Button zoomInButton_{nullptr};
    graf::windows::WorkspaceZoomStore zoomStore_;
    graf::windows::AppLocaleStore localeStore_;
    TextBlock flyoutHeaderText_{nullptr};
    Button flyoutSettingsButton_{nullptr};
    Button flyoutLocalSettingsButton_{nullptr};
    TextBlock custodyHeader_{nullptr};
    TextBlock custodyStatus_{nullptr};
    ContentControl selectedRecordingPanel_{nullptr};
    TextBlock selectedRecordingStatus_{nullptr};
    Button selectedLocalRemovalButton_{nullptr};
    std::uint64_t selectedRecordingRevision_ = 0;
    std::optional<ProblemTarget> selectedRecording_, presentedProblem_;
    std::vector<ProblemTarget> pendingProblems_; // at most 256, current context only
    graf::windows::NotificationPreferenceStore problemStore_ = graf::windows::NotificationPreferenceStore::native();
    std::uint64_t problemContextEpoch_ = 0, problemAuthGeneration_ = 0;
    std::optional<std::uint64_t> observedAuthGeneration_;
    bool observedNetworkAccount_ = false;
    std::optional<graf::windows::DesktopAccountIdentity> sharedActivationAccount_;
    std::string selectedRecordingDisplayKey_;
    std::string selectedLocalRecordingId_;
    Window settingsWindow_{nullptr};
    struct PendingLocalAction {
        std::variant<graf::windows::WebView2Host::LocalRecordingRequest, ProblemTarget> source;
        std::uint64_t epoch = 0, ticket = 0;
        std::uint64_t selectionRevision = 0;
    };
    static_assert(std::is_nothrow_move_constructible_v<PendingLocalAction> && std::is_nothrow_move_assignable_v<PendingLocalAction>);
    std::optional<PendingLocalAction> pendingManualSend_, pendingLocalRemoval_;
    std::unique_ptr<graf::windows::ExportSavePanel> audioExportPanel_;
    std::optional<std::uint64_t> pendingAudioExportId_;
    std::wstring pendingAudioExportName_;
    bool audioExportDialogCompleted_ = false;
    DispatcherQueueTimer stateTimer_{nullptr};
    DispatcherQueueTimer placementTimer_{nullptr};
    winrt::Microsoft::UI::Windowing::AppWindow placementAppWindow_{nullptr};
    winrt::event_token placementChanged_{}, placementTick_{};
    graf::windows::MainWindowPlacementEvents placementEvents_;
    bool placementSubscribed_ = false;
    std::unique_ptr<graf::windows::WindowsTray> tray_;
    graf::windows::NativeSystemMicrophoneMuteService micMute_;
    std::unique_ptr<graf::windows::NativeGlobalMicrophoneHotkey> micHotkey_;
    std::unique_ptr<graf::windows::FloatingRecordingPill> floatingPill_;
    bool wasCaptureActive_ = false;
    bool exitMuteCleanedUp_ = false;
    bool pendingPrivacyPause_ = false;
    bool pendingPrivacyResume_ = false;
    struct PendingExternalMicEvent {
        bool shouldMute = false;
        graf::windows::MicrophoneMuteOrigin origin = graf::windows::MicrophoneMuteOrigin::externalSystemMute;
    };
    std::optional<PendingExternalMicEvent> pendingExternalMicEvent_;
    graf::windows::MicrophoneMuteOrigin pendingPrivacyOrigin_ = graf::windows::MicrophoneMuteOrigin::userControl;
    graf::windows::SystemMicrophoneMuteApplyOutcome pendingPauseOutcome_ = graf::windows::SystemMicrophoneMuteApplyOutcome::recordingOnly;
    std::uint64_t pillNoticeSequence_ = 0;
    std::optional<graf::windows::FloatingPillNotice> activePillNotice_;
    HWND mainWindowHandle_ = nullptr;
    std::shared_ptr<std::atomic_bool> permissionDialogOpen_ = std::make_shared<std::atomic_bool>(false);
    std::shared_ptr<std::atomic_bool> quitDialogOpen_ = std::make_shared<std::atomic_bool>(false);
    bool problemBannerDismissed_ = false;
    std::shared_ptr<graf::windows::AgentConnectorsService> agentConnectors_;
    std::shared_ptr<std::atomic_bool> agentConnectorBusy_ = std::make_shared<std::atomic_bool>(false);
    std::thread agentConnectorThread_;
    bool storageWarningAttention_ = false;
    bool lastPauseVisualInitialized_ = false;
    bool lastPauseVisualPaused_ = false;
    bool lastPauseVisualPending_ = false;
    bool lastSettingsRefreshInitialized_ = false;
    bool lastSettingsRefreshActive_ = false;
    std::wstring lastSettingsRefreshStorageWarning_;
    std::wstring lastSettingsRefreshCustodySummary_;
    Border localFallback_{nullptr};
    bool webViewAttached_ = false;
    TextBlock captureStatus_{nullptr};
    TextBlock captureOutcomeText_{nullptr};
    ULONGLONG recordingStartedAt_ = 0;
    TextBlock readinessText_{nullptr};
    Button diagnosticsButton_{nullptr};
    ComboBox microphonePicker_{nullptr};
    TextBlock microphoneSourceText_{nullptr};
    TextBlock privacyNotice_{nullptr};
    std::string microphoneChoicesKey_;
    std::wstring microphoneSettingError_;
    bool updatingMicrophonePicker_ = false;
    ULONGLONG lastReadinessCheck_ = 0;
    ULONGLONG lastTrayAvailabilityCheck_ = 0;
    StackPanel meters_{nullptr};
    TextBlock metersTitle_{nullptr};
    TextBlock microphoneMeterLabel_{nullptr};
    TextBlock systemMeterLabel_{nullptr};
    Grid microphoneMeter_{nullptr};
    Border microphoneMeterFill_{nullptr};
    Grid systemRenderMeter_{nullptr};
    Border systemRenderMeterFill_{nullptr};
    Button permissionButton_{nullptr};
    TextBlock runtimeText_{nullptr};
    TextBlock trayFailureText_{nullptr};
    TextBlock fallbackHeading_{nullptr};
    TextBlock fallbackSubtitle_{nullptr};
    ProgressRing fallbackLoadingRing_{nullptr};
    StackPanel fallbackActionsRow_{nullptr};
    Button fallbackLocalSettingsButton_{nullptr};
    TextBlock fallbackCabinetTitle_{nullptr};
    TextBlock fallbackCabinetDetail_{nullptr};
    Button fallbackCabinetAction_{nullptr};
    TextBlock autoRecordTitle_{nullptr};
    Button automaticSettingsButton_{nullptr};
    Button fallbackWebViewDownloadButton_{nullptr};
    Grid onboardingOverlay_{nullptr};
    TextBlock onboardingStepBadge_{nullptr};
    TextBlock onboardingTitle_{nullptr};
    TextBlock onboardingSubtitle_{nullptr};
    StackPanel onboardingSoundPanel_{nullptr};
    Border onboardingSoundCard_{nullptr};
    TextBlock onboardingMicStatusText_{nullptr};
    TextBlock onboardingMicGuideText_{nullptr};
    Button onboardingSoundTestBtn_{nullptr};
    TextBlock onboardingSoundTestStatus_{nullptr};
    Grid onboardingSoundTestMeter_{nullptr};
    Border onboardingSoundTestMeterFill_{nullptr};
    CheckBox onboardingSystemOnlyToggle_{nullptr};
    StackPanel onboardingWorkflowPanel_{nullptr};
    Border onboardingWorkflowCard_{nullptr};
    ComboBox onboardingAutoRecordPicker_{nullptr};
    CheckBox onboardingAutoStartToggle_{nullptr};
    TextBlock onboardingStartupNote_{nullptr};
    StackPanel onboardingCalendarPanel_{nullptr};
    Border onboardingCalendarCard_{nullptr};
    Button onboardingConnectCalendarBtn_{nullptr};
    TextBlock onboardingTrialNote_{nullptr};
    Button onboardingOpenMicSettingsBtn_{nullptr};
    Button onboardingOpenDemoBtn_{nullptr};
    Button onboardingBackBtn_{nullptr};
    Button onboardingNextBtn_{nullptr};
    Button onboardingLaterBtn_{nullptr};
    graf::windows::WindowsOnboardingFlags onboardingFlags_;
    graf::windows::WindowsOnboardingStep onboardingStep_ = graf::windows::WindowsOnboardingStep::sound;
    graf::windows::WindowsPermissionCompanion permissionCompanion_;
    std::wstring appDisplayName_ = L"GRAF";
    bool onboardingAutoOpened_ = false;
    bool updatingOnboardingControls_ = false;
    bool startupTaskEnabled_ = false;
    std::wstring startupTaskStatusNote_;
    std::string lastPublishedOnboardingJson_;
    std::string pendingBrowserAuthVerifier_;
    std::future<graf::windows::DesktopHttpTransport::DesktopAuthExchangeResult> authExchangeFuture_;
    std::unique_ptr<graf::windows::WasapiCaptureWorker> onboardingMicTestWorker_;
    std::unique_ptr<graf::windows::WasapiCaptureWorker> onboardingRenderTestWorker_;
    struct OnboardingSoundTestLevels {
        std::atomic<float> mic{0.0F};
        std::atomic<float> render{0.0F};
        std::atomic_bool micDetected{false};
        std::atomic_bool renderDetected{false};
    };
    std::shared_ptr<OnboardingSoundTestLevels> onboardingSoundTestLevels_ = std::make_shared<OnboardingSoundTestLevels>();
    bool onboardingSoundTestActive_ = false;
    bool onboardingSoundTestBeepPending_ = false;
    ULONGLONG onboardingSoundTestStartedAt_ = 0;
    TextBlock autoRecordDetail_{nullptr};
    Button recordButton_{nullptr};
    Button pauseButton_{nullptr};
    Button stopButton_{nullptr};
    std::unique_ptr<NativeCapture> capture_;
    std::unique_ptr<graf::windows::ProductAttributionHandoffStore> attribution_;
    std::optional<std::uint64_t> attributionAccountGeneration_;
    bool attributionSignInRequested_ = false;
    bool lastDrainTimeout_ = false;
    std::unique_ptr<graf::windows::MeetingReminderPresenter> reminders_;
    std::vector<std::pair<std::string, CheckBox>> localNotificationToggles_;
    ComboBox localNotificationOffset_{nullptr};
    Button localNotificationTest_{nullptr};
    TextBlock localNotificationStatus_{nullptr};
    bool updatingLocalNotifications_ = false;
    std::uint64_t localNotificationEpoch_ = 0;
    std::uint64_t notificationInteractionEpoch_ = 0;
    bool notificationInteractionAllowed_ = false;
    struct CalendarFlight {
        std::uint64_t id = 0, interactionEpoch = 0;
        graf::windows::CalendarJoinContext context;
        std::optional<graf::windows::WebView2Host::CalendarJoinRequest> document;
        std::optional<ReminderIntent> native;
        std::optional<graf::windows::UpcomingMeetingRow> menu;
        std::optional<graf::windows::CalendarJoinWork> work;
        std::string https;
        bool browser = false;
        bool hideRequested = false;
        bool retryDialog = false, retryOffered = false;
        std::optional<std::chrono::steady_clock::time_point> confirmedAt;
        graf::windows::CalendarJoinResult reported{graf::windows::CalendarJoinState::resolving};
    };
    graf::windows::CalendarJoinOperation calendarJoin_;
    graf::windows::CalendarNativeLauncher calendarLauncher_;
    std::optional<CalendarFlight> calendarFlight_;
    std::thread calendarResolverThread_;
    std::future<graf::windows::CalendarJoinResolution> calendarResolverFuture_;
    ContentDialog calendarDialog_{nullptr};
    winrt::Windows::Foundation::IAsyncOperation<ContentDialogResult> calendarDialogOperation_{nullptr};
    std::size_t calendarCalling_ = 0;
    std::optional<ReminderIntent> pendingReminderAction_, reminderFlightAction_;
    std::future<graf::windows::CalendarReminderResponse> reminderFuture_;
    std::shared_ptr<std::atomic_bool> reminderCancellation_;
    graf::windows::ReminderRequestIdentity reminderRequestIdentity_;
    std::optional<std::uint64_t> reminderRejectedGeneration_;
    ULONGLONG lastReminderRequest_ = 0;
    std::future<graf::windows::DesktopHttpTransport::SummarySyncBatchResponse> summarySyncFuture_;
    std::shared_ptr<std::atomic_bool> summarySyncCancellation_;
    graf::windows::ReminderRequestIdentity summarySyncRequestIdentity_;
    graf::windows::DesktopHttpTransport::SummarySyncTracker summarySyncTracker_;
    std::optional<std::uint64_t> summarySyncRejectedGeneration_;
    ULONGLONG lastSummarySyncRequest_ = 0;
    ULONGLONG summarySyncDeferUntil_ = 0;
    bool summarySyncPendingNow_ = false;
    std::unique_ptr<graf::windows::CabinetWindow> cabinet_;
    std::shared_ptr<std::atomic_bool> alive_ = std::make_shared<std::atomic_bool>(true);
    std::wstring localActionNotice_;
    std::wstring previousLocalActionNotice_;
    std::shared_ptr<std::atomic_bool> localActionDialogOpen_ = std::make_shared<std::atomic_bool>(false);
    graf::windows::WindowsAppUpdateController appUpdate_;
    Window updateWindow_{nullptr};
    StackPanel updateContent_{nullptr};
    TextBlock updateTitle_{nullptr};
    TextBlock updateDetail_{nullptr};
    Button updateCheckButton_{nullptr};
    Button updateInstallButton_{nullptr};
    Button updateStoreButton_{nullptr};
    Button updateCancelButton_{nullptr};
    Button updateCloseButton_{nullptr};
    std::size_t shellMutations_ = 0;
    bool recordingNoticeReconcileQueued_ = false;
    bool updateBadgeVisible_ = false;
    bool shuttingDown_ = false;
    ULONGLONG lastStateTick_ = 0;
    bool exitRequested_ = false;
    Button trayExitButton_{nullptr};
    ULONGLONG lastUploadRecovery_ = 0;
    // The appearance the cabinet asked for. The app starts with the system one,
    // which is what macOS shows before the page announces its own.
    // Объявление кабинета как есть и решённая тема: «system» — это не тема, а
    // указание спросить систему.
    std::string announcedAppearance_ = "system";
    bool shellIsDark_ = true;
    bool shellHighContrast_ = false;
    bool mainWindowSized_ = false;
    Grid settingsContent_{nullptr};
    StackPanel indicatorPanel_{nullptr};
    std::size_t deletionSelectionsInFlight_ = 0;
    graf::windows::CustodyString deletionRequestId_;
    std::uint64_t deletionDocumentGeneration_ = 0, deletionJobId_ = 0;
    std::optional<graf::windows::NativeCapture::DeletionCompletion> deletionReply_;
    std::size_t deletionReplyCalling_ = 0;
    ULONGLONG lastLocalPurge_ = 0;
    graf::windows::VerifiedTargetRegistry verifiedTargets_{graf::windows::VerifiedTargetRegistry::bundled()};
    graf::windows::AutomaticRecordingPolicy automaticPolicy_{verifiedTargets_};
    bool rememberAutomaticChoice_ = false;
    std::string automaticPromptId_;
    ComboBox bulkAutomaticPreference_{nullptr};
    TextBlock automaticSettingsError_{nullptr};
    std::vector<std::pair<graf::windows::VerifiedTargetIdentity, ComboBox>> automaticPreferencePickers_;
    bool updatingAutomaticPreferences_ = false;
    bool automaticPreferenceError_ = false;
    graf::windows::TargetDetectionSnapshot detectionSnapshot_;
    std::future<graf::windows::TargetDetectionSnapshot> detectionFuture_;
    graf::windows::DetectionClock::time_point lastDetectionRequest_{};
    graf::windows::DetectionClock::time_point detectionNotBefore_{};
    std::string automaticPromptTargetKey_;
    std::uint64_t automaticPromptGeneration_ = 0;
    bool registryCacheLoaded_ = false;
    graf::windows::MeetingDetectionTelemetryPreferenceStore telemetryPrefStore_ =
        graf::windows::MeetingDetectionTelemetryPreferenceStore::native();
    // Enabled by default per owner decision; persists in HKCU and sends metadata-only rollups.
    bool meetingTelemetryUploadAllowed_ = telemetryPrefStore_.read ? telemetryPrefStore_.read() : true;
    bool updatingTelemetryPreference_ = false;
    CheckBox telemetryUploadToggle_{nullptr};
    TextBlock telemetrySettingsError_{nullptr};
    std::optional<std::uint64_t> registryAuthGeneration_;
    std::optional<std::uint64_t> registryFutureGeneration_;
    graf::windows::RegistrySyncScheduler registrySyncScheduler_;
    std::future<graf::windows::RegistryFetchResponse> registryFuture_;
    graf::windows::MeetingDetectionTelemetrySync telemetrySync_;
    std::optional<std::uint64_t> telemetryFutureGeneration_;
    std::future<graf::windows::TelemetryUploadResponse> telemetryFuture_;
    graf::windows::WindowsBrowserExtensionBridgeInstaller browserBridgeInstaller_;
    graf::windows::WindowsBrowserExtensionBridgeServer browserBridgeServer_{graf::windows::WindowsBrowserExtensionBridgeInstaller::defaultPipeName("GRAF")};
    graf::windows::WindowsBrowserBridgeStatus browserBridgeStatus_;
    bool browserBridgeProvisioned_ = false;
    TextBlock browserBridgeStatusText_{nullptr};
};

namespace {

int verifyAudioBackendForInstalledPackage() noexcept {
    UINT32 packageFullNameLength = 0;
    if (GetCurrentPackageFullName(&packageFullNameLength, nullptr) != ERROR_INSUFFICIENT_BUFFER) {
        return 2;
    }
    try {
        const auto processor = graf::windows::GrafAEC3WebRtcAdapter::create();
        // Distinct success code prevents an old executable's normal/mutex
        // exit (0) from being mistaken for execution of this self-check.
        return processor && processor->ready() ? 73 : 2;
    } catch (...) {
        return 2;
    }
}

} // namespace

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR, int) {
    // Local package verification: no devices, UI, profile, files or network.
    // create() executes the real reverse-before-microphone 10 ms self-check.
    // Check the process command line and MSIX launch payload; packaged shell
    // activation may provide arguments outside GetCommandLineW().
    int argumentCount = 0;
    auto arguments = CommandLineToArgvW(GetCommandLineW(), &argumentCount);
    if (!arguments) return 2;
    const bool verifyAudioBackend = argumentCount == 2 &&
        std::wstring_view(arguments[1]) == L"--verify-audio-backend";
    LocalFree(arguments);
    if (verifyAudioBackend) {
        return verifyAudioBackendForInstalledPackage();
    }
    try {
        winrt::init_apartment(winrt::apartment_type::single_threaded);
        using winrt::Microsoft::Windows::AppLifecycle::AppInstance;
        const auto current = AppInstance::GetCurrent();
        const auto activation = current.GetActivatedEventArgs();
        if (activation.Kind() == winrt::Microsoft::Windows::AppLifecycle::ExtendedActivationKind::Launch) {
            const auto launch = activation.Data().try_as<
                winrt::Windows::ApplicationModel::Activation::ILaunchActivatedEventArgs>();
            if (launch && launch.Arguments() == L"--verify-audio-backend") {
                return verifyAudioBackendForInstalledPackage();
            }
        }
        // Seed the cold event and subscribe before publishing this instance.
        // A newer redirected handoff must never be overwritten by the cold one.
        graf::windows::app::receiveActivation(activation);
        const auto token = current.Activated([](auto const&, auto const& args) {
            graf::windows::app::receiveActivation(args);
        });
        const auto instance = AppInstance::FindOrRegisterForKey(L"GRAF.Windows.Desktop");
        if (!instance.IsCurrent()) {
            current.Activated(token);
            graf::windows::app::redirectActivation(instance, activation);
            return 0;
        }
        graf::windows::AppStrings::Initialize(graf::windows::AppLocaleStore{});
        winrt::Microsoft::UI::Xaml::Application::Start([](auto&&) {
            winrt::make<GrafApp>();
        });
        current.Activated(token);
        return 0;
    } catch (const winrt::hresult_error& error) {
        const std::wstring title = tr(StringId::AppLaunchErrorTitle);
        MessageBoxW(nullptr, error.message().c_str(), title.c_str(), MB_OK | MB_ICONERROR);
        return static_cast<int>(error.code().value);
    } catch (...) {
        const std::wstring message = tr(StringId::AppLaunchErrorUnknown);
        const std::wstring title = tr(StringId::AppLaunchErrorTitle);
        MessageBoxW(nullptr, message.c_str(), title.c_str(), MB_OK | MB_ICONERROR);
        return 1;
    }
}

#else

int main() { return 0; }

#endif
