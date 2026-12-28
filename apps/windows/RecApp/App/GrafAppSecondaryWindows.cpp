#include "GrafAppSecondaryWindows.h"

#ifdef _WIN32
#include "GrafAppWidgets.h"
#include "../Support/AppStrings.h"

#include <winrt/Microsoft.UI.Xaml.Automation.h>
#include <winrt/Microsoft.UI.Xaml.Automation.Peers.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.UI.Text.h>

namespace graf::windows::app {

using namespace winrt;
using namespace winrt::Microsoft::UI::Xaml;
using namespace winrt::Microsoft::UI::Xaml::Controls;
using winrt::Windows::UI::Text::FontWeights;

UpdateWindowViews buildUpdateWindowViews(bool isDark) {
    UpdateWindowViews views;
    views.content = StackPanel();
    views.content.RequestedTheme(isDark ? ElementTheme::Dark : ElementTheme::Light);
    views.content.Spacing(18);
    views.content.Padding(Thickness{24, 24, 24, 24});
    views.content.Background(themeBrush(L"ApplicationPageBackgroundThemeBrush"));

    views.title = TextBlock();
    views.title.Text(winrt::hstring(AppStrings::Text(StringId::UpdateWindowTitle)));
    styleText(views.title, 24, FontWeights::SemiBold());
    views.content.Children().Append(views.title);

    views.detail = TextBlock();
    styleText(views.detail, 14);
    winrt::Microsoft::UI::Xaml::Automation::AutomationProperties::SetLiveSetting(
        views.detail,
        winrt::Microsoft::UI::Xaml::Automation::Peers::AutomationLiveSetting::Polite);
    views.content.Children().Append(views.detail);

    views.checkButton = styledButton(std::wstring(AppStrings::Text(StringId::UpdateCheckAgainButton)), false);
    setAccessible(views.checkButton, std::wstring(AppStrings::Text(StringId::UpdateCheckAgainA11y)),
        std::wstring(AppStrings::Text(StringId::UpdateCheckAgainHelp)));
    views.content.Children().Append(views.checkButton);

    views.installButton = styledButton(std::wstring(AppStrings::Text(StringId::UpdateInstallButton)), true);
    setAccessible(views.installButton, std::wstring(AppStrings::Text(StringId::UpdateInstallA11y)),
        std::wstring(AppStrings::Text(StringId::UpdateInstallHelp)));
    views.content.Children().Append(views.installButton);

    views.storeButton = styledButton(std::wstring(AppStrings::Text(StringId::UpdateOpenStoreButton)), true);
    setAccessible(views.storeButton, std::wstring(AppStrings::Text(StringId::UpdateOpenStoreA11y)),
        std::wstring(AppStrings::Text(StringId::UpdateOpenStoreHelp)));
    views.storeButton.Visibility(Visibility::Collapsed);
    views.content.Children().Append(views.storeButton);

    views.cancelButton = styledButton(std::wstring(AppStrings::Text(StringId::UpdateCancelButton)));
    setAccessible(views.cancelButton, std::wstring(AppStrings::Text(StringId::UpdateCancelA11y)),
        std::wstring(AppStrings::Text(StringId::UpdateCancelHelp)));
    views.content.Children().Append(views.cancelButton);

    views.closeButton = styledButton(std::wstring(AppStrings::Text(StringId::CommonClose)));
    views.content.Children().Append(views.closeButton);
    return views;
}

ContentDialog buildPermissionOnboardingDialog(XamlRoot const& xamlRoot) {
    ContentDialog dialog;
    dialog.XamlRoot(xamlRoot);
    dialog.Title(box_value(winrt::hstring(AppStrings::Text(StringId::PermDialogTitle))));
    dialog.Content(box_value(winrt::hstring(AppStrings::Text(StringId::PermDialogBody))));
    dialog.PrimaryButtonText(winrt::hstring(AppStrings::Text(StringId::PermDialogOpenSettings)));
    dialog.SecondaryButtonText(winrt::hstring(AppStrings::Text(StringId::PermDialogCheckAgain)));
    dialog.CloseButtonText(winrt::hstring(AppStrings::Text(StringId::CommonLater)));
    return dialog;
}

} // namespace graf::windows::app
#endif
