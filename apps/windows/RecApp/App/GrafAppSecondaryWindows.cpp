#include "GrafAppSecondaryWindows.h"

#ifdef _WIN32
#include "GrafAppWidgets.h"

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

    auto title = TextBlock();
    title.Text(L"Обновления GRAF");
    styleText(title, 24, FontWeights::SemiBold());
    views.content.Children().Append(title);

    views.detail = TextBlock();
    styleText(views.detail, 14);
    winrt::Microsoft::UI::Xaml::Automation::AutomationProperties::SetLiveSetting(
        views.detail,
        winrt::Microsoft::UI::Xaml::Automation::Peers::AutomationLiveSetting::Polite);
    views.content.Children().Append(views.detail);

    views.checkButton = styledButton(L"Проверить снова", false);
    setAccessible(views.checkButton, L"Проверить обновления GRAF",
        L"Проверка не прерывает запись и не устанавливает обновление");
    views.content.Children().Append(views.checkButton);

    views.installButton = styledButton(L"Установить обновление", true);
    setAccessible(views.installButton, L"Установить обновление GRAF",
        L"Дождаться завершения фоновых операций и передать установку Windows. Во время записи установка недоступна");
    views.content.Children().Append(views.installButton);

    views.storeButton = styledButton(L"Открыть в Microsoft Store", true);
    setAccessible(views.storeButton, L"Открыть GRAF в Microsoft Store",
        L"Открывает страницу GRAF в Microsoft Store для проверки обновлений");
    views.storeButton.Visibility(Visibility::Collapsed);
    views.content.Children().Append(views.storeButton);

    views.cancelButton = styledButton(L"Отменить обновление");
    setAccessible(views.cancelButton, L"Отменить обновление GRAF",
        L"После начала установки нужно дождаться подтверждения отмены от Windows");
    views.content.Children().Append(views.cancelButton);

    views.closeButton = styledButton(L"Закрыть");
    views.content.Children().Append(views.closeButton);
    return views;
}

ContentDialog buildPermissionOnboardingDialog(XamlRoot const& xamlRoot) {
    ContentDialog dialog;
    dialog.XamlRoot(xamlRoot);
    dialog.Title(box_value(L"Разрешите запись звука"));
    dialog.Content(box_value(L"Для записи вашей речи и системного звука GRAF нужен доступ к микрофону и аудиоустройству Windows.\n\n"
        L"1. Нажмите «Открыть настройки».\n"
        L"2. Включите доступ к микрофону вообще и для GRAF в списке приложений.\n"
        L"3. Вернитесь сюда и нажмите «Проверить еще раз».\n\n"
        L"Если переключатель нельзя включить, возможно, доступ ограничил администратор компьютера."));
    dialog.PrimaryButtonText(L"Открыть настройки");
    dialog.SecondaryButtonText(L"Проверить еще раз");
    dialog.CloseButtonText(L"Позже");
    return dialog;
}

} // namespace graf::windows::app
#endif
