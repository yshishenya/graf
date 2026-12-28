#pragma once

#ifdef _WIN32
#include <windows.h>
#ifdef GetClassName
#undef GetClassName
#endif
#ifdef GetCurrentTime
#undef GetCurrentTime
#endif

#include <winrt/Microsoft.UI.Xaml.h>
#include <winrt/Microsoft.UI.Xaml.Controls.h>

#include <functional>

namespace graf::windows::app {

struct UpdateWindowViews {
    winrt::Microsoft::UI::Xaml::Controls::StackPanel content{nullptr};
    winrt::Microsoft::UI::Xaml::Controls::TextBlock title{nullptr};
    winrt::Microsoft::UI::Xaml::Controls::TextBlock detail{nullptr};
    winrt::Microsoft::UI::Xaml::Controls::Button checkButton{nullptr};
    winrt::Microsoft::UI::Xaml::Controls::Button installButton{nullptr};
    winrt::Microsoft::UI::Xaml::Controls::Button storeButton{nullptr};
    winrt::Microsoft::UI::Xaml::Controls::Button cancelButton{nullptr};
    winrt::Microsoft::UI::Xaml::Controls::Button closeButton{nullptr};
};

[[nodiscard]] UpdateWindowViews buildUpdateWindowViews(bool isDark);
[[nodiscard]] winrt::Microsoft::UI::Xaml::Controls::ContentDialog buildPermissionOnboardingDialog(
    winrt::Microsoft::UI::Xaml::XamlRoot const& xamlRoot);

} // namespace graf::windows::app
#endif
