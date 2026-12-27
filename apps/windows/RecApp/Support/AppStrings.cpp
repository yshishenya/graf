#include "AppStrings.h"

#include "../Storage/AtomicFileStore.h"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <fstream>
#include <system_error>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#include <combaseapi.h>
#include <knownfolders.h>
#include <shlobj.h>
#endif

namespace graf::windows {
namespace {

constexpr std::size_t kMaxLocaleFileBytes = 256;

std::atomic<AppLocale> g_locale{AppLocale::Ru};
std::atomic<AppLocaleMode> g_localeMode{AppLocaleMode::Auto};

struct CatalogEntry {
    StringId id;
    std::wstring_view ru;
    std::wstring_view en;
    std::string_view ruUtf8;
    std::string_view enUtf8;
};

#define GRAF_ENTRY(id, ruLiteral, enLiteral) \
    CatalogEntry{StringId::id, L"" ruLiteral, L"" enLiteral, ruLiteral, enLiteral}

constexpr CatalogEntry kCatalog[] = {
    // Common / Shared Actions & Labels
    GRAF_ENTRY(CommonCancel, "Отмена", "Cancel"),
    GRAF_ENTRY(CommonClose, "Закрыть", "Close"),
    GRAF_ENTRY(CommonConfirm, "Подтвердить", "Confirm"),
    GRAF_ENTRY(CommonRetry, "Повторить", "Retry"),
    GRAF_ENTRY(CommonBack, "Назад", "Back"),
    GRAF_ENTRY(CommonSettings, "Настройки", "Settings"),
    GRAF_ENTRY(CommonMeetings, "Встречи", "Meetings"),
    GRAF_ENTRY(CommonRecordings, "Записи", "Recordings"),
    GRAF_ENTRY(CommonRecording, "Запись", "Recording"),
    GRAF_ENTRY(CommonRecordingPrefix, "Запись ", "Recording "),
    GRAF_ENTRY(CommonAutoRecord, "Автозапись", "Auto-record"),
    GRAF_ENTRY(CommonMicrophone, "Микрофон", "Microphone"),
    GRAF_ENTRY(CommonSystemAudio, "Системный звук", "System audio"),
    GRAF_ENTRY(CommonStartRecording, "Начать запись", "Start recording"),
    GRAF_ENTRY(CommonStop, "Остановить", "Stop"),
    GRAF_ENTRY(CommonStopRecording, "Остановить запись", "Stop recording"),
    GRAF_ENTRY(CommonMuteMicrophone, "Выключить микрофон", "Mute microphone"),
    GRAF_ENTRY(CommonUnmuteMicrophone, "Включить микрофон", "Unmute microphone"),
    GRAF_ENTRY(CommonWaitEllipsis, "Подождите…", "Please wait…"),
    GRAF_ENTRY(CommonQuitGraf, "Закрыть GRAF", "Quit GRAF"),
    GRAF_ENTRY(CommonOpenGraf, "Открыть GRAF", "Open GRAF"),
    GRAF_ENTRY(CommonOpen, "Открыть", "Open"),
    GRAF_ENTRY(CommonOpenRecording, "Открыть запись", "Open recording"),
    GRAF_ENTRY(CommonLater, "Позже", "Later"),
    GRAF_ENTRY(CommonPlay, "Воспроизвести", "Play"),
    GRAF_ENTRY(CommonPause, "Пауза", "Pause"),
    GRAF_ENTRY(CommonDeleteBoundary,
               "Удалить встречу везде, где ее контролирует GRAF.",
               "Delete this meeting everywhere GRAF controls."),

    // Recording Indicator
    GRAF_ENTRY(IndicatorIdle, "Запись не активна", "Not recording"),
    GRAF_ENTRY(IndicatorCheckingReadiness, "Проверка готовности", "Checking readiness"),
    GRAF_ENTRY(IndicatorReady, "Готово к записи", "Ready to record"),
    GRAF_ENTRY(IndicatorStarting, "Запуск записи", "Starting recording"),
    GRAF_ENTRY(IndicatorRecording, "Идет запись", "Recording"),
    GRAF_ENTRY(IndicatorPaused, "Идет запись · микрофон выключен", "Recording · mic muted"),
    GRAF_ENTRY(IndicatorDegraded, "Запись ограничена", "Recording with issues"),
    GRAF_ENTRY(IndicatorStopping, "Остановка записи", "Stopping recording"),
    GRAF_ENTRY(IndicatorFinalizing, "Сохранение записи", "Saving recording"),
    GRAF_ENTRY(IndicatorSavedLocal, "Сохранено локально", "Saved locally"),
    GRAF_ENTRY(IndicatorQueued, "Ожидает отправки", "Waiting to upload"),
    GRAF_ENTRY(IndicatorUploaded, "Отправлено", "Uploaded"),
    GRAF_ENTRY(IndicatorBlocked, "Запись недоступна", "Recording unavailable"),
    GRAF_ENTRY(IndicatorFailed, "Запись завершилась с ошибкой", "Recording failed"),
    GRAF_ENTRY(IndicatorUnknown, "Состояние записи неизвестно", "Recording status unknown"),
    GRAF_ENTRY(IndicatorAccessibleStop, "GRAF: остановить запись", "GRAF: stop recording"),
    GRAF_ENTRY(IndicatorAccessibleInactive, "GRAF: запись не активна", "GRAF: not recording"),

    // Recording Failure Outcomes
    GRAF_ENTRY(OutcomeMicPermissionDenied,
               "Нет доступа к микрофону. Откройте «Разрешения Windows» и разрешите доступ к микрофону, "
               "затем повторите запись.",
               "Microphone access is denied. Open Windows permissions, allow microphone access, "
               "and try recording again."),
    GRAF_ENTRY(OutcomeMicEndpointUnavailable,
               "Микрофон недоступен. Выберите другое устройство записи в панели «Запись».",
               "Microphone is unavailable. Choose another input device in the Recording panel."),
    GRAF_ENTRY(OutcomeRenderEndpointUnavailable,
               "Системный звук недоступен. Проверьте устройство воспроизведения в параметрах Windows.",
               "System audio is unavailable. Check your playback device in Windows Settings."),
    GRAF_ENTRY(OutcomeFormatNormalizationUnavailable,
               "Не удалось подготовить звук к записи. Проверьте устройство и повторите попытку.",
               "Couldn't prepare audio for recording. Check your audio device and try again."),
    GRAF_ENTRY(OutcomeAecUnavailableRetained,
               "Сбой обработки эха. Подтвержденный фрагмент сохранен локально, но не отправлен. "
               "Повторите запись.",
               "Echo cancellation failed. The confirmed portion was saved locally and not uploaded. "
               "Try recording again."),
    GRAF_ENTRY(OutcomeAecUnavailableNotRetained,
               "Сбой обработки эха. Фрагмент записи не сохранен. Повторите запись.",
               "Echo cancellation failed. No recording was saved. Try recording again."),
    GRAF_ENTRY(OutcomeAacEncoderUnavailable,
               "Не удалось запустить кодирование звука. Перезапустите GRAF и повторите запись.",
               "Couldn't start audio encoding. Restart GRAF and try recording again."),
    GRAF_ENTRY(OutcomeStorageUnavailable,
               "Не хватает места для записи. Освободите место на диске и повторите попытку.",
               "Not enough disk space to record. Free up disk space and try again."),
    GRAF_ENTRY(OutcomeQueueOverflow,
               "Очередь отправки переполнена. Дождитесь отправки записей и повторите попытку.",
               "The upload queue is full. Wait for recordings to finish uploading and try again."),
    GRAF_ENTRY(OutcomeEndpointInvalidated,
               "Устройство звука отключилось во время записи. Подключите его и повторите запись.",
               "Your audio device disconnected during the recording. Reconnect it and try recording again."),
    GRAF_ENTRY(OutcomeClockDiscontinuity,
               "Нарушилась синхронизация звука. Скопируйте диагностику, "
               "проверьте устройство звука и повторите запись.",
               "Audio synchronization was interrupted. Copy diagnostics, "
               "check your audio device, and try recording again."),
    GRAF_ENTRY(OutcomeActiveSessionExists,
               "Запись уже идет. Остановите текущую запись перед новой.",
               "A recording is already in progress. Stop the current recording before starting a new one."),
    GRAF_ENTRY(OutcomeInterruptedRetained,
               "Запись прервана. Подтвержденный фрагмент сохранен локально, но не отправлен. "
               "Проверьте устройство перед новой записью.",
               "Recording was interrupted. The confirmed portion was saved locally and not uploaded. "
               "Check your audio device before recording again."),
    GRAF_ENTRY(OutcomeSaveFailed,
               "Не удалось сохранить запись. Проверьте устройство и свободное место перед новой попыткой.",
               "Couldn't save the recording. Check your audio device and available disk space before trying again."),

    // Automatic Recording Prompt & Policy
    GRAF_ENTRY(AutoPrefAlways, "Всегда", "Always"),
    GRAF_ENTRY(AutoPrefAsk, "Спрашивать", "Ask"),
    GRAF_ENTRY(AutoPrefNever, "Никогда", "Never"),
    GRAF_ENTRY(AutoPromptTitle, "Записать встречу?", "Record this meeting?"),
    GRAF_ENTRY(AutoPromptBody,
               "Запись начнется через {0} с. При наведении курсора таймер останавливается. "
               "Будет записан общий звук устройства и микрофон.",
               "Recording starts in {0}s. Hover to pause the timer. "
               "System audio and your microphone will be recorded."),
    GRAF_ENTRY(AutoPromptPrimary, "Записать", "Record"),
    GRAF_ENTRY(AutoPromptSecondary, "Не записывать", "Don't record"),
    GRAF_ENTRY(AutoPromptRemember, "Запомнить выбор", "Remember my choice"),

    // Windows Tray
    GRAF_ENTRY(TrayRetryRecording, "Повторить запись", "Retry recording"),
    GRAF_ENTRY(TrayUpcomingMeetings, "Ближайшие встречи", "Upcoming meetings"),
    GRAF_ENTRY(TrayCheckForUpdates, "Проверить обновления…", "Check for updates…"),
    GRAF_ENTRY(TrayFocusNotification, "Перейти к уведомлению", "Go to notification"),
    GRAF_ENTRY(TrayNoNotifications, "Уведомлений пока нет", "No notifications yet"),
    GRAF_ENTRY(TrayNotificationHistory, "История уведомлений", "Notification history"),
    GRAF_ENTRY(TrayTooltipMuted,
               "GRAF — микрофон выключен, системный звук записывается",
               "GRAF — mic muted, system audio recording"),
    GRAF_ENTRY(TrayStatusUnavailable, "Статус недоступен", "Status unavailable"),

    // Recording Notice Cards
    GRAF_ENTRY(NoticeWindowTitle, "Уведомление GRAF", "GRAF Notification"),
    GRAF_ENTRY(NoticeCloseButtonA11y, "Закрыть уведомление", "Close notification"),
    GRAF_ENTRY(NoticeShortTitle, "Запись не сохранена", "Recording not saved"),
    GRAF_ENTRY(NoticeShortBody,
               "Записи короче 30 секунд не сохраняются.",
               "Recordings under 30 seconds aren't saved."),
    GRAF_ENTRY(NoticeShortHistory,
               "Запись не сохранена — короче 30 секунд",
               "Recording not saved — under 30 seconds"),
    GRAF_ENTRY(NoticeShortDontShow, "Не показывать", "Don't show again"),
    GRAF_ENTRY(NoticeSummaryReadyHistory, "Итоги встречи готовы", "Meeting AI Notes ready"),
    GRAF_ENTRY(NoticeProblemHistory, "Запись требует вашего внимания", "Recording needs your attention"),
    GRAF_ENTRY(NoticeOpeningSuffix, "\nОткрываем…", "\nOpening…"),

    // Meeting Reminders & Summary Notifications
    GRAF_ENTRY(ReminderInProgress, "Идет сейчас", "Happening now"),
    GRAF_ENTRY(ReminderInProgressWithTime, "Идет сейчас · {0}", "Happening now · {0}"),
    GRAF_ENTRY(ReminderStartingSoon, "Встреча скоро начнется", "Meeting starting soon"),
    GRAF_ENTRY(ReminderStartsAt, "Начало в {0}", "Starts at {0}"),
    GRAF_ENTRY(ReminderAllDay, "Весь день", "All day"),
    GRAF_ENTRY(ReminderDefaultMeeting, "Встреча", "Meeting"),
    GRAF_ENTRY(ReminderUntitled, "Без названия", "Untitled"),
    GRAF_ENTRY(ReminderCalendarMeeting, "Встреча в календаре", "Calendar meeting"),
    GRAF_ENTRY(ReminderOpenAndRecord, "Открыть и записать", "Open & record"),
    GRAF_ENTRY(ReminderSettingsSignInRequired,
               "Войдите в GRAF, чтобы изменить настройки уведомлений.",
               "Sign in to GRAF to change notification settings."),
    GRAF_ENTRY(ReminderSettingsSaveFailed,
               "Не сохранено. Действуют прежние настройки.",
               "Changes couldn't be saved. Your previous settings remain active."),
    GRAF_ENTRY(ReminderSettingsSavedLocal, "Сохранено на этом компьютере", "Saved on this computer"),
    GRAF_ENTRY(ReminderTestTitle, "Проверка уведомлений GRAF", "GRAF Notification Test"),
    GRAF_ENTRY(ReminderTestBody,
               "Так выглядит напоминание о встрече.",
               "This is how meeting reminders will appear."),
    GRAF_ENTRY(ReminderTestShown,
               "Проверочное уведомление показано в правом верхнем углу.",
               "Test notification shown in the top-right corner."),
    GRAF_ENTRY(ReminderTestOccupied,
               "Проверочное уведомление не заменило уже показанное важное сообщение.",
               "Test notification didn't replace the important notice currently on screen."),
    GRAF_ENTRY(ReminderTestFailed,
               "Не удалось показать карточку. Повторите проверку уведомлений.",
               "Couldn't display the notification card. Try testing notifications again."),
    GRAF_ENTRY(ReminderJoinBusy,
               "Подключение еще завершается. Повторите после завершения.",
               "Still connecting to the previous meeting. Try again once it finishes."),
    GRAF_ENTRY(ReminderJoinFailed,
               "Не удалось подключиться. Повторите подключение или откройте календарь GRAF.",
               "Couldn't join the meeting. Try again or open the GRAF calendar."),
    GRAF_ENTRY(SummaryReadyTitle, "Итоги готовы", "AI Notes ready"),
    GRAF_ENTRY(SummaryDefaultMeetingTitle, "Встреча в GRAF", "GRAF Meeting"),
    GRAF_ENTRY(SummaryFailedTitle, "Не удалось собрать итоги", "Couldn't generate AI Notes"),
    GRAF_ENTRY(SummaryFailedBody,
               "Расшифровка на месте — можно повторить.",
               "Your transcript is safe — you can try again."),

    // App Updates
    GRAF_ENTRY(UpdateWindowTitle, "Обновления GRAF", "GRAF Updates"),
    GRAF_ENTRY(UpdateCheckAgainButton, "Проверить снова", "Check again"),
    GRAF_ENTRY(UpdateCheckAgainA11y, "Проверить обновления GRAF", "Check for GRAF updates"),
    GRAF_ENTRY(UpdateCheckAgainHelp,
               "Проверка не прерывает запись и не устанавливает обновление",
               "Checking won't interrupt a recording or install an update"),
    GRAF_ENTRY(UpdateInstallButton, "Установить обновление", "Install update"),
    GRAF_ENTRY(UpdateInstallA11y, "Установить обновление GRAF", "Install GRAF update"),
    GRAF_ENTRY(UpdateInstallHelp,
               "Дождаться завершения фоновых операций и передать установку Windows. "
               "Во время записи установка недоступна",
               "Waits for background tasks to finish and hands installation off to Windows. "
               "Unavailable while recording"),
    GRAF_ENTRY(UpdateCancelButton, "Отменить обновление", "Cancel update"),
    GRAF_ENTRY(UpdateCancelA11y, "Отменить обновление GRAF", "Cancel GRAF update"),
    GRAF_ENTRY(UpdateCancelHelp,
               "После начала установки нужно дождаться подтверждения отмены от Windows",
               "Once installation starts, Windows must confirm cancellation"),
    GRAF_ENTRY(UpdateDetailFinishingPrevious,
               "Завершаем предыдущую проверку… После этого можно будет проверить обновления снова.",
               "Finishing the previous check… You can check for updates again once it completes."),
    GRAF_ENTRY(UpdateDetailWaitingWindows,
               "Не удалось получить состояние проверки. Ожидаем завершения запроса Windows; "
               "затем можно будет повторить.",
               "Couldn't read the update check status. Waiting for Windows to finish the request "
               "before you can try again."),
    GRAF_ENTRY(UpdateDetailNoPackage,
               "Проверка работает только в установленном приложении GRAF. "
               "Запустите установленную версию и повторите проверку.",
               "Update checks only work in the installed GRAF app. "
               "Open the installed app and check again."),
    GRAF_ENTRY(UpdateDetailNoAssociation,
               "Эта сборка не проверяет обновления автоматически. "
               "Обновите GRAF обычным способом установки.",
               "This build doesn't check for updates automatically. "
               "Update GRAF using your usual installer."),
    GRAF_ENTRY(UpdateDetailInvalidSource,
               "Источник обновлений не прошел проверку безопасности. "
               "Обновите GRAF вручную из проверенного источника.",
               "The update source didn't pass security checks. "
               "Update GRAF manually from a trusted source."),
    GRAF_ENTRY(UpdateDetailUnsupported,
               "Windows не позволяет проверить обновления на этом компьютере. Обновите GRAF вручную.",
               "Windows doesn't allow automatic update checks on this computer. Update GRAF manually."),
    GRAF_ENTRY(UpdateDetailTimeout,
               "Проверка или подготовка обновления не завершилась вовремя. Повторите попытку.",
               "Checking or preparing the update timed out. Try again."),
    GRAF_ENTRY(UpdateDetailNoApprovedRelease,
               "Установить обновление из приложения пока нельзя. Обновите GRAF вручную.",
               "In-app installation isn't available right now. Update GRAF manually."),
    GRAF_ENTRY(UpdateDetailCaptureActive,
               "Обновление не начато: сначала остановите запись и дождитесь ее сохранения.",
               "Update not started: stop your recording first and wait until it is saved."),
    GRAF_ENTRY(UpdateDetailCustodyUnhealthy,
               "Обновление не начато: сначала устраните ошибку локального хранилища.",
               "Update not started: resolve the local storage issue first."),
    GRAF_ENTRY(UpdateDetailNotReady,
               "Условия установки изменились или приложение еще не готово. Обновление не начато.",
               "Installation conditions changed or the app isn't ready yet. Update was not started."),
    GRAF_ENTRY(UpdateDetailRestartFailed,
               "Не удалось подготовить перезапуск приложения. Обновление не начато.",
               "Couldn't prepare the app to restart. Update was not started."),
    GRAF_ENTRY(UpdateDetailIdle,
               "Проверьте, есть ли обновление GRAF.",
               "Check if a newer version of GRAF is available."),
    GRAF_ENTRY(UpdateDetailChecking,
               "Проверяем обновления через Windows… Запись продолжает работать.",
               "Checking for updates via Windows… Recording stays available."),
    GRAF_ENTRY(UpdateDetailCurrent,
               "Обновлений нет: у вас последняя версия GRAF.",
               "You're up to date with the latest version of GRAF."),
    GRAF_ENTRY(UpdateDetailAvailable,
               "Доступна новая версия GRAF. Запись не прерывается. "
               "Если в окне нет кнопки «Установить обновление», установите новую версию так же, как вы ставили GRAF.",
               "A new version of GRAF is available. Active recordings aren't interrupted. "
               "If the \"Install update\" button isn't shown, install the update the same way you installed GRAF."),
    GRAF_ENTRY(UpdateDetailRequired,
               "Вышло обязательное обновление GRAF. Запись не прерывается. "
               "Если в окне нет кнопки «Установить обновление», установите новую версию так же, как вы ставили GRAF.",
               "A required GRAF update is available. Active recordings aren't interrupted. "
               "If the \"Install update\" button isn't shown, install the update the same way you installed GRAF."),
    GRAF_ENTRY(UpdateDetailUnknown,
               "Windows не смогла определить наличие обновлений. Повторите проверку позже.",
               "Windows couldn't determine whether an update is available. Try again later."),
    GRAF_ENTRY(UpdateDetailUnavailable,
               "Проверка обновлений сейчас недоступна. Повторите ее позже.",
               "Update checks are currently unavailable. Try again later."),
    GRAF_ENTRY(UpdateDetailError,
               "Не удалось выполнить операцию обновления. "
               "Проверьте подключение к интернету и повторите попытку.",
               "The update couldn't be completed. "
               "Check your internet connection and try again."),
    GRAF_ENTRY(UpdateDetailPreparing,
               "Готовимся к обновлению: завершаем операции с файлами. "
               "Новая запись временно недоступна. Подготовку можно отменить.",
               "Preparing to update: finishing file operations. "
               "Starting new recordings is temporarily disabled. You can still cancel."),
    GRAF_ENTRY(UpdateDetailInstalling,
               "Windows выполняет обновление или завершает его отмену. "
               "Новая запись недоступна до завершения операции. Перезапуск приложения не гарантирован.",
               "Windows is installing the update or finishing cancellation. "
               "New recordings are unavailable until it completes. Automatic restart isn't guaranteed."),
    GRAF_ENTRY(UpdateDetailInstalled,
               "Windows завершила операцию обновления. "
               "Если приложение не перезапустилось, откройте его снова.",
               "Windows finished the update. "
               "If GRAF didn't reopen automatically, launch it again."),
    GRAF_ENTRY(UpdateDetailCancelled,
               "Операция обновления отменена. Можно проверить обновления снова.",
               "Update canceled. You can check for updates again anytime."),
    GRAF_ENTRY(UpdateDetailFallback, "Повторите проверку обновлений.", "Check for updates again."),

    // Permission Onboarding Dialog
    GRAF_ENTRY(PermDialogTitle, "Разрешите запись звука", "Allow audio recording"),
    GRAF_ENTRY(PermDialogBody,
               "Для записи вашей речи и системного звука GRAF нужен доступ к микрофону и аудиоустройству Windows.\n\n"
               "1. Нажмите «Открыть настройки».\n"
               "2. Включите доступ к микрофону вообще и для GRAF в списке приложений.\n"
               "3. Вернитесь сюда и нажмите «Проверить еще раз».\n\n"
               "Если переключатель нельзя включить, возможно, доступ ограничил администратор компьютера.",
               "To record your voice and system audio, GRAF needs access to your microphone and Windows audio device.\n\n"
               "1. Click \"Open settings\".\n"
               "2. Turn on microphone access and enable it for GRAF in the app list.\n"
               "3. Return here and click \"Check again\".\n\n"
               "If the toggle is disabled, access may be restricted by your computer's administrator."),
    GRAF_ENTRY(PermDialogOpenSettings, "Открыть настройки", "Open settings"),
    GRAF_ENTRY(PermDialogCheckAgain, "Проверить еще раз", "Check again"),

    // NativeCapture Readiness, Custody, Storage & Devices
    GRAF_ENTRY(CaptureDefaultDeviceName, "Устройство Windows", "Windows audio device"),
    GRAF_ENTRY(CapturePrivacySaving, "Сохраняем изменение записи микрофона…", "Updating microphone state…"),
    GRAF_ENTRY(CapturePrivacyFailed,
               "Не удалось изменить паузу микрофона. Проверьте состояние записи и повторите действие.",
               "Couldn't toggle the microphone. Check recording status and try again."),
    GRAF_ENTRY(CustodyStorageUnavailable,
               "Защищенное локальное хранилище недоступно. Записи не изменены.",
               "Protected local storage is unavailable. Your recordings haven't been changed."),
    GRAF_ENTRY(CustodyCheckingState,
               "Проверяем состояние локальных записей. Записи не изменены.",
               "Checking local recordings. Your recordings haven't been changed."),
    GRAF_ENTRY(CustodyDamaged,
               "Требуют проверки: {0}. Локальные записи не отправлены.",
               "Needs attention: {0}. Local recordings haven't been uploaded."),
    GRAF_ENTRY(CustodyBlocked,
               "Отправка приостановлена сервером: {0}. Автоматические попытки остановлены.",
               "Upload paused by server: {0}. Automatic retries have stopped."),
    GRAF_ENTRY(CustodyNeedsAuth,
               "Нужен вход — локальные записи ждут отправки",
               "Sign-in required — local recordings are waiting to upload"),
    GRAF_ENTRY(CustodyWaitingSignIn,
               "Локальные записи ждут входа в аккаунт.",
               "Local recordings are waiting for you to sign in."),
    GRAF_ENTRY(CustodyAccountUnconfirmed,
               "Не удалось подтвердить аккаунт для отправки. Записи остаются на компьютере.",
               "Couldn't confirm your account for upload. Recordings stay safely on this computer."),
    GRAF_ENTRY(CustodyQueuedChecking,
               "В очереди: {0} · проверяем отправку",
               "Queued: {0} · checking upload"),
    GRAF_ENTRY(CustodyQueuedSaved,
               "В очереди: {0} · сохранены на компьютере",
               "Queued: {0} · saved on this computer"),
    GRAF_ENTRY(CustodyAllUploaded, "Все локальные записи отправлены", "All local recordings uploaded"),
    GRAF_ENTRY(CustodyQueueEmpty, "Локальная очередь пуста", "Local queue is empty"),
    GRAF_ENTRY(StorageCheckingSpace, "Проверяем место на диске…", "Checking disk space…"),
    GRAF_ENTRY(StorageInsufficientSpace,
               "При последней проверке было недостаточно места для сохранения. Проверьте свободное место на диске.",
               "The last check found too little disk space to save recordings. Check available disk space."),
    GRAF_ENTRY(StorageCheckFailed, "Не удалось проверить место на диске", "Couldn't check disk space"),
    GRAF_ENTRY(StorageLowSpace,
               "Мало места для локальных записей. Проверьте свободное место на диске.",
               "Low disk space for local recordings. Check available disk space."),
    GRAF_ENTRY(ReadinessReady,
               "Микрофон и системный звук готовы",
               "Microphone and system audio are ready"),
    GRAF_ENTRY(ReadinessMicPermission,
               "Разрешите доступ к микрофону в настройках Windows",
               "Allow microphone access in Windows Settings"),
    GRAF_ENTRY(ReadinessMicUnavailable,
               "Микрофон не найден или недоступен",
               "Microphone not found or unavailable"),
    GRAF_ENTRY(ReadinessRenderUnavailable,
               "Устройство вывода не найдено",
               "Output device not found"),
    GRAF_ENTRY(ReadinessFormatUnsupported,
               "Формат устройства пока не поддерживается",
               "Audio device format isn't supported yet"),
    GRAF_ENTRY(ReadinessAecUnavailable,
               "Обработка эха еще не установлена",
               "Echo cancellation isn't installed yet"),
    GRAF_ENTRY(ReadinessStorageUnavailable,
               "Нет доступа к локальному хранилищу",
               "Can't access local storage"),
    GRAF_ENTRY(ReadinessAacUnavailable,
               "Недоступен кодировщик AAC. Для Windows N установите Media Feature Pack и перезапустите GRAF.",
               "AAC encoder is unavailable. On Windows N, install the Media Feature Pack and restart GRAF."),
    GRAF_ENTRY(ReadinessChecking, "Проверяем готовность записи", "Checking recording readiness"),
    GRAF_ENTRY(SourceMicUnavailable,
               "Выбранный микрофон недоступен. Подключите его или выберите другой.",
               "Selected microphone is unavailable. Reconnect it or choose another one."),
    GRAF_ENTRY(SourceMicLabel, "Микрофон: {0}", "Microphone: {0}"),
    GRAF_ENTRY(SourceOutputUnavailableSuffix, " · Вывод недоступен", " · Output unavailable"),
    GRAF_ENTRY(SourceSystemAudioSuffix, " · Системный звук: {0}", " · System audio: {0}"),

    // WebView2 Local Statuses, Export Save Panel, Native Settings Bridge
    GRAF_ENTRY(LocalStatusUnowned, "Не назначена", "Unassigned"),
    GRAF_ENTRY(LocalStatusCalendarDecision,
               "Сохранена локально · ожидает календарного решения",
               "Saved locally · awaiting calendar match"),
    GRAF_ENTRY(LocalStatusCalendarReplay,
               "Сохранена локально · ожидает подтверждения отправки",
               "Saved locally · awaiting upload confirmation"),
    GRAF_ENTRY(LocalStatusPending, "Ожидает отправки", "Waiting to upload"),
    GRAF_ENTRY(LocalStatusUploading, "Отправляется", "Uploading"),
    GRAF_ENTRY(LocalStatusRetryStopped,
               "Автоматические повторы остановлены",
               "Automatic retries stopped"),
    GRAF_ENTRY(LocalStatusRetryWaiting,
               "Ожидает повторной отправки",
               "Waiting to retry upload"),
    GRAF_ENTRY(LocalStatusNeedsAuth,
               "Не удалось подтвердить аккаунт для отправки",
               "Couldn't confirm account for upload"),
    GRAF_ENTRY(LocalStatusUploaded, "Отправлено", "Uploaded"),
    GRAF_ENTRY(LocalStatusQuarantined,
               "Требует проверки · не отправлена",
               "Needs attention · not uploaded"),
    GRAF_ENTRY(LocalStatusServerRejected,
               "Сервер отклонил запись без возможности повторной отправки",
               "Rejected by server — cannot retry"),
    GRAF_ENTRY(LocalStatusNeedsAdmin,
               "Ожидает действия администратора рабочего пространства",
               "Waiting for workspace admin action"),
    GRAF_ENTRY(LocalStatusBlockedLocal,
               "Отправка невозможна без исправления на этом компьютере",
               "Can't upload until fixed on this computer"),
    GRAF_ENTRY(LocalStatusNeedsReview, "Требует проверки", "Needs attention"),
    GRAF_ENTRY(WebPaymentPopupA11y, "Оплата GRAF", "GRAF Checkout"),
    GRAF_ENTRY(NativeSettingsSaveRefused, "Настройку не удалось сохранить.", "Couldn't save setting."),
    GRAF_ENTRY(NativeSettingsActionFailed, "Не удалось выполнить действие.", "Couldn't complete action."),
    GRAF_ENTRY(ExportSaveDialogTitle, "Сохранить файл", "Save file"),
    GRAF_ENTRY(ExportSaveMessageTitle, "Сохранение файла", "Save file"),
    GRAF_ENTRY(ExportSaveInvalidPath,
               "Выберите папку на этом компьютере и укажите допустимое имя файла.",
               "Choose a folder on this computer and enter a valid file name."),
    GRAF_ENTRY(ExportSaveFileExists,
               "Файл с таким именем уже существует. Укажите другое имя или папку.",
               "A file with this name already exists. Choose a different name or folder."),
    GRAF_ENTRY(ExportSaveConflictRetry,
               "Файл с таким именем не удалось сохранить. Выберите другое имя или папку.",
               "Couldn't save the file with this name. Choose a different name or folder."),
    GRAF_ENTRY(ExportSaveFolderUnavailable,
               "Выбранная папка недоступна. Укажите другую папку на этом компьютере.",
               "The selected folder is unavailable. Choose another folder on this computer."),

    // AppMain Startup, Title Bar, Strip & Indicator
    GRAF_ENTRY(AppStartupShellError,
               "Не удалось инициализировать Windows shell",
               "Couldn't initialize the Windows shell"),
    GRAF_ENTRY(AppTrayUnavailableInitial,
               "Значок GRAF недоступен. Управляйте записью в этом окне; кнопка «Остановить» остается доступной.",
               "The GRAF tray icon is unavailable. Control recording from this window; the Stop button stays available."),
    GRAF_ENTRY(AppTrayUnavailableRefresh,
               "Значок GRAF недоступен. Окно остается открытым для управления записью. Для выхода выберите «Закрыть GRAF».",
               "The GRAF tray icon is unavailable. This window stays open to control recording. Select \"Quit GRAF\" to exit."),
    GRAF_ENTRY(AppCabinetUnavailableSettingsHint,
               "Кабинет пока недоступен. Используйте «Локальные настройки» или войдите в кабинет.",
               "The workspace isn't available yet. Use Local settings or sign in."),
    GRAF_ENTRY(AppStartupFailedTitle, "GRAF не удалось запустить", "GRAF couldn't start"),
    GRAF_ENTRY(AppLaunchErrorTitle, "Ошибка запуска GRAF", "GRAF startup error"),
    GRAF_ENTRY(AppLaunchErrorUnknown, "Неизвестная ошибка запуска GRAF", "Unknown error while starting GRAF"),
    GRAF_ENTRY(TitleBarBack, "Назад в кабинете", "Back"),
    GRAF_ENTRY(TitleBarForward, "Вперед в кабинете", "Forward"),
    GRAF_ENTRY(TitleBarReload, "Обновить кабинет", "Reload"),
    GRAF_ENTRY(TitleBarZoomOut, "Уменьшить масштаб кабинета", "Zoom out"),
    GRAF_ENTRY(TitleBarZoomOutTooltip, "Уменьшить масштаб кабинета (Ctrl+-)", "Zoom out (Ctrl+-)"),
    GRAF_ENTRY(TitleBarZoomReset, "Сбросить масштаб кабинета", "Reset zoom"),
    GRAF_ENTRY(TitleBarZoomResetTooltip, "Сбросить масштаб кабинета (Ctrl+0)", "Reset zoom (Ctrl+0)"),
    GRAF_ENTRY(TitleBarZoomIn, "Увеличить масштаб кабинета", "Zoom in"),
    GRAF_ENTRY(TitleBarZoomInTooltip, "Увеличить масштаб кабинета (Ctrl+=)", "Zoom in (Ctrl+=)"),
    GRAF_ENTRY(StripIndicatorHelp, "Нативный индикатор записи GRAF", "GRAF native recording indicator"),
    GRAF_ENTRY(StripSuffixMicLost,
               " · Микрофон отключен · Только системный звук",
               " · Mic disconnected · System audio only"),
    GRAF_ENTRY(StripSuffixSystemOnly,
               " · Системный звук записывается",
               " · System audio recording"),
    GRAF_ENTRY(StripSuffixSystemAndMic,
               " · Системный звук и микрофон",
               " · System audio & mic"),
    GRAF_ENTRY(IndicatorWindowTitle, "Запись — GRAF", "Recording — GRAF"),
    GRAF_ENTRY(IndicatorStartingEllipsis, "Запуск записи…", "Starting recording…"),
    GRAF_ENTRY(IndicatorStopA11y, "Остановить запись GRAF", "Stop GRAF recording"),
    GRAF_ENTRY(IndicatorOpenFailed,
               "Не удалось открыть индикатор записи. Перезапустите GRAF перед записью.",
               "Couldn't open the recording indicator. Restart GRAF before recording."),

    // AppMain Cabinet Fallback & Runtime Status
    GRAF_ENTRY(FallbackSubtitle,
               "Кабинет загрузится после входа. Нативная запись и локальная сохранность работают отдельно от веб-страницы.",
               "Your workspace will load after you sign in. Native recording and local cache work independently of the web view."),
    GRAF_ENTRY(FallbackLoadingMeetingsTitle, "Загружаем встречи…", "Loading meetings…"),
    GRAF_ENTRY(FallbackLoadingMeetingsDetail,
               "Подождите немного — запись и локальная очередь работают отдельно.",
               "Just a moment — recording and your local queue work independently."),
    GRAF_ENTRY(FallbackRetryLoad, "Повторить загрузку", "Reload"),
    GRAF_ENTRY(FallbackRetryLoadA11y, "Повторить загрузку кабинета", "Reload workspace"),
    GRAF_ENTRY(FallbackRetryLoadHelp,
               "Запись и локальная очередь не сбрасываются",
               "Your recording and local queue won't be reset"),
    GRAF_ENTRY(FallbackLocalSettings, "Локальные настройки", "Local settings"),
    GRAF_ENTRY(FallbackOpenFailedTitle, "Не удалось открыть кабинет", "Couldn't open workspace"),
    GRAF_ENTRY(FallbackOpenFailedDetail,
               "Повторите загрузку. Нативная запись остается доступной.",
               "Try reloading. Native recording stays available."),
    GRAF_ENTRY(FallbackOpenFailedDetailWithCode,
               "Запись доступна отдельно. Повторите загрузку. {0}",
               "Recording remains available separately. Try reloading. {0}"),
    GRAF_ENTRY(RuntimeUnavailable,
               "Кабинет недоступен · локальная запись сохраняется на компьютере",
               "Workspace unavailable · local recordings stay on this computer"),
    GRAF_ENTRY(RuntimeLoading, "Загружаем кабинет…", "Loading workspace…"),
    GRAF_ENTRY(FallbackLoadingCabinetDetail,
               "Нативные управление записью и локальная очередь работают независимо.",
               "Native recording controls and the local queue work independently."),
    GRAF_ENTRY(RuntimeConnecting, "Подключаемся к кабинету…", "Connecting to workspace…"),
    GRAF_ENTRY(AuthReselectTitle, "Нужно выбрать пространство", "Select a workspace"),
    GRAF_ENTRY(AuthSignInTitle, "Нужно войти", "Sign in required"),
    GRAF_ENTRY(AuthReselectAction, "Войти и выбрать пространство", "Sign in and choose workspace"),
    GRAF_ENTRY(AuthSignInAction, "Войти в кабинет", "Sign in"),
    GRAF_ENTRY(AuthReselectDetail,
               "Доступ к выбранному пространству больше не подтвержден. "
               "Войдите снова и выберите доступное пространство. Запись на этом компьютере остается доступна.",
               "Access to the selected workspace is no longer confirmed. "
               "Sign in again and choose an available workspace. Recording on this computer remains available."),
    GRAF_ENTRY(AuthSignInDetail,
               "Войдите снова, чтобы видеть встречи. Запись на этом компьютере остается доступна.",
               "Sign in again to view your meetings. Recording on this computer remains available."),
    GRAF_ENTRY(AuthActionHelp,
               "Открыть вход и сохранить место возврата. Локальные записи не удаляются.",
               "Opens sign-in and preserves your current page. Local recordings won't be deleted."),
    GRAF_ENTRY(RuntimeSigningIn, "Вход в кабинет", "Signing in"),
    GRAF_ENTRY(RuntimeUnprivileged,
               "Открыта веб-страница · локальная запись работает отдельно",
               "Web page open · local recording works independently"),
    GRAF_ENTRY(RuntimeReady, "Кабинет GRAF открыт", "GRAF workspace connected"),

    // AppMain Inspector Panel
    GRAF_ENTRY(InspectorHide, "Скрыть панель управления", "Hide control panel"),
    GRAF_ENTRY(InspectorShow, "Показать панель управления", "Show control panel"),
    GRAF_ENTRY(InspectorShowHelp, "Раскрывает правую панель GRAF", "Expands the GRAF side panel"),
    GRAF_ENTRY(InspectorCaptureStatusA11y, "Статус записи", "Recording status"),
    GRAF_ENTRY(InspectorCaptureStatusHelp,
               "Текущее состояние нативной записи GRAF",
               "Current status of GRAF native recording"),
    GRAF_ENTRY(InspectorCaptureStatusPrefix, "Статус записи: {0}", "Recording status: {0}"),
    GRAF_ENTRY(InspectorStartSystemAudioA11y,
               "Начать запись системного звука",
               "Start recording system audio"),
    GRAF_ENTRY(InspectorCopyDiagnostics, "Скопировать диагностику", "Copy diagnostics"),
    GRAF_ENTRY(InspectorCopyDiagnosticsA11y,
               "Скопировать диагностику последней завершенной записи",
               "Copy diagnostics from the last completed recording"),
    GRAF_ENTRY(InspectorCopyDiagnosticsHelp,
               "Только технические состояния и счетчики, без аудио, текста встреч, путей и токенов",
               "Technical states and counters only — no audio, meeting text, file paths, or tokens"),
    GRAF_ENTRY(InspectorDiagnosticsCopied,
               "Диагностика последней завершенной записи скопирована. Аудио и текст встреч в нее не входят.",
               "Diagnostics from the last completed recording copied. Audio and meeting content are not included."),
    GRAF_ENTRY(InspectorDiagnosticsCopyFailed,
               "Не удалось скопировать диагностику. Повторите действие.",
               "Couldn't copy diagnostics. Try again."),
    GRAF_ENTRY(InspectorMicPickerHeader, "Микрофон записи", "Recording microphone"),
    GRAF_ENTRY(InspectorMicPickerA11y, "Выбрать микрофон записи", "Choose recording microphone"),
    GRAF_ENTRY(InspectorMicPickerHelp,
               "Источник можно изменить до начала записи",
               "You can change the input before starting a recording"),
    GRAF_ENTRY(InspectorMicSaveFailed,
               "Не удалось сохранить выбор микрофона",
               "Couldn't save microphone selection"),
    GRAF_ENTRY(InspectorMicDefaultWindows, "По умолчанию Windows", "Windows default"),
    GRAF_ENTRY(InspectorMicSelectedUnavailable,
               "Выбранный микрофон недоступен",
               "Selected microphone unavailable"),
    GRAF_ENTRY(InspectorPrivacyNotice,
               "GRAF не видит статус микрофона во встрече. Используйте «Выключить микрофон» или «Остановить».",
               "GRAF doesn't detect your meeting app's mute state. Use Mute microphone or Stop here."),
    GRAF_ENTRY(InspectorLevelsTitle, "Уровни записи", "Audio levels"),
    GRAF_ENTRY(InspectorMicLevelA11y, "Уровень микрофона", "Microphone level"),
    GRAF_ENTRY(InspectorSystemLevelA11y, "Уровень системного звука", "System audio level"),
    GRAF_ENTRY(InspectorAllowMicButton, "Разрешить микрофон", "Allow microphone"),
    GRAF_ENTRY(InspectorAllowMicA11y, "Разрешить доступ к микрофону", "Allow microphone access"),
    GRAF_ENTRY(InspectorAllowMicHelp,
               "Открывает настройки конфиденциальности Windows",
               "Opens Windows privacy settings"),
    GRAF_ENTRY(InspectorAutoRecordCheckingUnavailable,
               "Проверка приложений недоступна",
               "App detection unavailable"),
    GRAF_ENTRY(InspectorConfigureAutoRecord, "Настроить автозапись", "Configure auto-record"),
    GRAF_ENTRY(InspectorLocalCopiesTitle, "Локальные копии", "Local cache"),
    GRAF_ENTRY(InspectorLocalCopiesDetail,
               "Запись сохраняется здесь и отправляется сама, когда есть сеть и вход.",
               "Recordings are saved locally and uploaded automatically when you're online and signed in."),
    GRAF_ENTRY(InspectorLocalQueueLoading, "Локальная очередь загружается…", "Loading local queue…"),
    GRAF_ENTRY(InspectorQuitAfterSaveA11y,
               "Закрыть GRAF после сохранения записи",
               "Quit GRAF after saving recording"),
    GRAF_ENTRY(InspectorAttentionA11y,
               "Локальная сохранность: требуется внимание",
               "Local cache: attention needed"),
    GRAF_ENTRY(InspectorDrainTimeout,
               "Не удалось завершить запись за 5 секунд. Ожидаем безопасного завершения обработки.",
               "Recording didn't finish within 5 seconds. Waiting for processing to complete safely."),
    GRAF_ENTRY(InspectorSavedLocal,
               "Запись сохранена на этом компьютере.",
               "Recording saved on this computer."),
    GRAF_ENTRY(InspectorMicLostActive,
               "Микрофон отключен. Продолжается только системный звук. Запись будет сохранена с ограничением.",
               "Microphone disconnected. Recording system audio only; this recording will be saved with limited audio."),
    GRAF_ENTRY(InspectorMicMutedActive,
               "Микрофон выключен. Системный звук продолжает записываться.",
               "Microphone muted. System audio is still recording."),
    GRAF_ENTRY(InspectorActiveBoth,
               "Общий системный звук и локальный микрофон",
               "System audio and local microphone"),

    // AppMain Local Playback
    GRAF_ENTRY(PlaybackWindowTitle, "Локальная запись", "Local recording"),
    GRAF_ENTRY(PlaybackChecking, "Проверяем локальную запись…", "Checking local recording…"),
    GRAF_ENTRY(PlaybackPlayA11y, "Воспроизвести локальную запись", "Play local recording"),
    GRAF_ENTRY(PlaybackPauseA11y, "Приостановить воспроизведение", "Pause playback"),
    GRAF_ENTRY(PlaybackRetryA11y, "Повторить открытие локальной записи", "Retry opening local recording"),
    GRAF_ENTRY(PlaybackSeekA11y, "Позиция воспроизведения", "Playback position"),
    GRAF_ENTRY(PlaybackSeekHelp,
               "Используйте клавиши со стрелками для перемотки.",
               "Use arrow keys to seek."),
    GRAF_ENTRY(PlaybackOpenBusy,
               "Запись сейчас недоступна или занята отправкой. Повторите открытие позже.",
               "This recording is currently unavailable or uploading. Try opening it later."),
    GRAF_ENTRY(PlaybackClosingPrevious, "Закрываем предыдущую запись…", "Closing previous recording…"),
    GRAF_ENTRY(PlaybackUnavailableRetry,
               "Запись недоступна или занята. Нажмите «Повторить», чтобы попробовать снова.",
               "Recording is unavailable or busy. Click Retry to try again."),
    GRAF_ENTRY(PlaybackUnavailableStopping,
               "Запись недоступна или занята. Завершаем воспроизведение…",
               "Recording is unavailable or busy. Stopping playback…"),
    GRAF_ENTRY(PlaybackFinished, "Воспроизведение завершено.", "Playback finished."),
    GRAF_ENTRY(PlaybackEnded, "Запись закончилась", "Recording ended"),
    GRAF_ENTRY(PlaybackPlaying, "Воспроизведение", "Playing"),

    // AppMain Local Send, Claim & Deletion Notices / Dialogs
    GRAF_ENTRY(LocalSendSignIn,
               "Войдите в GRAF — запись остается на этом компьютере.",
               "Sign in to GRAF — your recording stays safely on this computer."),
    GRAF_ENTRY(LocalSendAccountUnconfirmed,
               "Сервер пока не подтвердил текущий аккаунт. Отправка приостановлена, запись сохранена локально.",
               "The server hasn't confirmed your current account yet. Upload is paused; your recording is saved locally."),
    GRAF_ENTRY(LocalSendStateChanged,
               "Состояние записи изменилось. Подтвердите отправку еще раз.",
               "Recording state changed. Confirm the upload again."),
    GRAF_ENTRY(LocalSendSavingRequest,
               "Сохраняем запрос отправки… Запись остается на этом компьютере.",
               "Saving upload request… Your recording stays on this computer."),
    GRAF_ENTRY(LocalSendRejected,
               "Аккаунт или состояние записи изменились либо отправка приостановлена. "
               "Дождитесь завершения текущего действия и повторите отправку.",
               "Your account or recording state changed, or uploads are paused. "
               "Wait for the current operation to finish and try again."),
    GRAF_ENTRY(LocalClaimDialogTitle, "Назначить и отправить запись?", "Assign and upload recording?"),
    GRAF_ENTRY(LocalClaimDialogBody,
               "Эта запись сделана без входа. Она будет закреплена за аккаунтом, в который вы сейчас вошли в GRAF, "
               "и отправлена в его рабочее пространство. Отмена оставит запись только на этом компьютере "
               "без назначения владельца.",
               "This recording was captured while signed out. It will be assigned to the account currently signed in to GRAF "
               "and uploaded to its workspace. Canceling keeps it on this computer without assigning an owner."),
    GRAF_ENTRY(LocalClaimDialogPrimary, "Назначить и отправить", "Assign & upload"),
    GRAF_ENTRY(LocalDeleteBusy,
               "Дождитесь завершения записи или отправки, затем удалите локальную копию.",
               "Wait for the recording or upload to finish before deleting the local copy."),
    GRAF_ENTRY(LocalDeleteDialogTitle, "Удалить локальную копию?", "Delete local copy?"),
    GRAF_ENTRY(LocalDeleteDialogBody,
               "Локальная копия выбранной записи будет перемещена в Корзину Windows. "
               "Уже отправленная запись на сервере не изменится.",
               "The local copy of this recording will be moved to the Recycle Bin. "
               "Any uploaded copy on the server won't be affected."),
    GRAF_ENTRY(LocalDeleteDialogPrimary, "Переместить в Корзину", "Move to Recycle Bin"),
    GRAF_ENTRY(LocalDeleteDeletingNotice,
               "Удаляем локальную копию… Запись на сервере не изменяется.",
               "Deleting local copy… Server recording is unchanged."),
    GRAF_ENTRY(LocalDeleteStateChangedRefresh,
               "Состояние записи изменилось. Обновите список и подтвердите удаление еще раз.",
               "Recording state changed. Refresh the list and confirm deletion again."),
    GRAF_ENTRY(LocalSendCommitted,
               "Запрос отправки сохранен. GRAF отправит запись с учетом ответа сервера.",
               "Upload request saved. GRAF will upload the recording as soon as the server accepts it."),
    GRAF_ENTRY(LocalSendCommitFailed,
               "Не удалось подтвердить сохранение запроса отправки. "
               "Запись остается на компьютере; проверьте состояние хранилища.",
               "Couldn't confirm the upload request. "
               "Your recording stays on this computer; check local storage status."),
    GRAF_ENTRY(LocalDeleteResultUnknown,
               "Результат удаления пока неизвестен. Проверьте состояние хранилища после перезапуска GRAF.",
               "Deletion result is still unknown. Check local storage status after restarting GRAF."),
    GRAF_ENTRY(LocalDeleteSaveFailed,
               "Не удалось сохранить запрос удаления. Локальная копия не удалена. "
               "Обновите список и подтвердите удаление еще раз.",
               "Couldn't save the deletion request. The local copy was not deleted. "
               "Refresh the list and try again."),
    GRAF_ENTRY(LocalDeleteCompleted,
               "Локальная копия больше не хранится в GRAF. Если файл был на диске, он перемещен в Корзину Windows. "
               "Запись на сервере не изменена.",
               "The local copy is no longer stored in GRAF. If a file was on disk, it was moved to the Recycle Bin. "
               "The server recording is unchanged."),
    GRAF_ENTRY(LocalDeletePending,
               "Удаление локальной копии еще не завершено. Намерение сохранено; "
               "GRAF повторит удаление после восстановления доступа. Проверьте очередь и Корзину.",
               "Local copy deletion isn't complete yet. Your request is saved and "
               "GRAF will retry once access is restored. Check the queue and Recycle Bin."),
    GRAF_ENTRY(ConfirmActionClosing,
               "Действие не выполнено: GRAF закрывается.",
               "Action canceled: GRAF is closing."),
    GRAF_ENTRY(ConfirmActionUpdating,
               "Действие не выполнено: готовится обновление GRAF. "
               "Повторите после завершения или отмены обновления.",
               "Action canceled: a GRAF update is being prepared. "
               "Try again after the update completes or is canceled."),
    GRAF_ENTRY(ConfirmActionFailed,
               "Не удалось завершить действие с локальной записью.",
               "Couldn't complete the action for this local recording."),
    GRAF_ENTRY(ConfirmActionCloseOtherDialog,
               "Закройте другое диалоговое окно и повторите действие.",
               "Close the other dialog and try again."),

    // AppMain Native Settings & Auto-record Statuses
    GRAF_ENTRY(SettingsWindowTitle, "Настройки GRAF", "GRAF Settings"),
    GRAF_ENTRY(SettingsApplicationsHeading, "Приложения", "Applications"),
    GRAF_ENTRY(SettingsAllAppsPicker, "Для всех приложений", "All applications"),
    GRAF_ENTRY(SettingsEmptyRegistry,
               "Список появится после загрузки проверенного реестра приложений. "
               "Сейчас автозапись недоступна; ручная запись остается доступной.",
               "The list will appear once the verified app catalog loads. "
               "Auto-record is unavailable right now; manual recording remains available."),
    GRAF_ENTRY(SettingsAutoRecordRulesHint,
               "«Спрашивать»: запись начнется через 8 секунд. При наведении курсора таймер останавливается. "
               "«Записать» и «Не записывать» действуют на текущую встречу. "
               "«Запомнить выбор» сохраняет «Всегда» или «Никогда» только после нажатия.",
               "\"Ask\": recording starts after 8 seconds. Hover to pause the timer. "
               "\"Record\" and \"Don't record\" apply to the current meeting. "
               "\"Remember my choice\" saves \"Always\" or \"Never\" only after you click."),
    GRAF_ENTRY(SettingsNotificationsTitle, "Уведомления на этом компьютере", "Notifications on this computer"),
    GRAF_ENTRY(SettingsNotificationsDetail,
               "GRAF показывает карточки, пока приложение запущено. "
               "Тихий режим скрывает необязательные уведомления, но не предложение автозаписи и не управление записью.",
               "GRAF shows notification cards while the app is running. "
               "Quiet mode hides optional notifications, but keeps auto-record prompts and recording controls visible."),
    GRAF_ENTRY(SettingsToggleReminders, "Напоминать о встречах", "Meeting reminders"),
    GRAF_ENTRY(SettingsToggleShowTitles, "Показывать названия встреч", "Show meeting titles"),
    GRAF_ENTRY(SettingsToggleShowShort, "Сообщать о коротких записях", "Notify about short recordings"),
    GRAF_ENTRY(SettingsToggleShowSummary, "Сообщать о готовности итогов", "Notify when AI Notes are ready"),
    GRAF_ENTRY(SettingsToggleSound, "Звук уведомлений", "Notification sound"),
    GRAF_ENTRY(SettingsToggleQuiet, "Тихий режим", "Quiet mode"),
    GRAF_ENTRY(SettingsWhenToRemind, "Когда напоминать", "When to remind"),
    GRAF_ENTRY(SettingsOffsetAtStart, "В момент начала", "At start time"),
    GRAF_ENTRY(SettingsOffsetOneMinute, "За минуту", "1 minute before"),
    GRAF_ENTRY(SettingsOffsetFiveMinutes, "За 5 минут", "5 minutes before"),
    GRAF_ENTRY(SettingsTestNotification, "Проверить уведомление", "Test notification"),
    GRAF_ENTRY(SettingsWindowsPermissionsTitle, "Разрешения Windows", "Windows permissions"),
    GRAF_ENTRY(SettingsOpenMicPrivacy, "Открыть настройки микрофона", "Open microphone settings"),
    GRAF_ENTRY(SettingsOpenSoundSettings, "Открыть настройки звука", "Open sound settings"),
    GRAF_ENTRY(SettingsOpenAccountInCabinet, "Настройки аккаунта в кабинете", "Account settings in workspace"),
    GRAF_ENTRY(SettingsOpenAccountA11y, "Открыть настройки аккаунта", "Open account settings"),
    GRAF_ENTRY(SettingsCabinetNotReady,
               "Кабинет пока не готов. Откройте настройки в главном окне.",
               "The workspace isn't ready yet. Open settings from the main window."),
    GRAF_ENTRY(SettingsAudioFooterNote,
               "GRAF записывает общий микс выбранного устройства вывода и отдельный физический микрофон. "
               "Запись сначала сохраняется локально и отправляется после входа.",
               "GRAF captures a mix of your selected output device and physical microphone. "
               "Recordings are saved locally first and uploaded after you sign in."),
    GRAF_ENTRY(SettingsNotChangedUpdating,
               "Настройка не изменена: готовится обновление GRAF.",
               "Setting not changed: a GRAF update is being prepared."),
    GRAF_ENTRY(SettingsAccountChanged,
               "Аккаунт изменился. Проверьте настройки и повторите действие.",
               "Account changed. Review your settings and try again."),
    GRAF_ENTRY(SettingsConfirmFailed,
               "Не удалось подтвердить настройку. Проверьте выбранные значения и повторите.",
               "Couldn't confirm the setting. Check your selections and try again."),
    GRAF_ENTRY(SettingsPickerMixedPlaceholder, "Разные настройки", "Mixed settings"),
    GRAF_ENTRY(SettingsAutoRecordPickerA11y, "Автозапись: {0}", "Auto-record: {0}"),
    GRAF_ENTRY(SettingsUnavailableUpdating,
               "Настройки недоступны во время обновления GRAF. Повторите после завершения или отмены обновления.",
               "Settings are unavailable while GRAF is updating. Try again after the update completes or is canceled."),
    GRAF_ENTRY(SettingsNotificationRequestUnsupported,
               "Обновите окно настроек. Запрос уведомлений не поддерживается.",
               "Refresh the settings window. This notification request isn't supported."),
    GRAF_ENTRY(SettingsUnknownPage, "Неизвестная страница настроек.", "Unknown settings page."),
    GRAF_ENTRY(SettingsUnknownAction, "Неизвестное действие.", "Unknown action."),
    GRAF_ENTRY(SettingsUnknownAutoRule, "Неизвестное значение автозаписи.", "Unknown auto-record setting."),
    GRAF_ENTRY(SettingsAppNotInCatalog, "Приложение не найдено в списке.", "Application not found in the list."),
    GRAF_ENTRY(SettingsAutoSaveFailed,
               "Настройки не сохранены. Предыдущий выбор продолжает действовать.",
               "Settings couldn't be saved. Your previous choices remain active."),
    GRAF_ENTRY(AutoRecordNoRegistry,
               "Нет проверенного реестра приложений. Ручная запись доступна.",
               "No verified app catalog loaded. Manual recording is available."),
    GRAF_ENTRY(AutoRecordMeetingDetected,
               "Обнаружена встреча — ожидаем ваш выбор",
               "Meeting detected — waiting for your choice"),
    GRAF_ENTRY(AutoRecordActiveHint,
               "Идет запись. Остановить ее можно в панели записи.",
               "Recording in progress. You can stop it in the Recording panel."),
    GRAF_ENTRY(AutoRecordWaiting,
               "Ожидаем встречу. Действует выбранный режим автозаписи.",
               "Waiting for a meeting. Your selected auto-record mode is active."),
    GRAF_ENTRY(AutoRecordPausedReadiness,
               "Автозапись приостановлена. Проверьте готовность записи в панели управления.",
               "Auto-record paused. Check recording readiness in the control panel."),
    GRAF_ENTRY(AutoRecordDetectionFailed,
               "Не удалось проверить приложения. Автозапись приостановлена.",
               "Couldn't scan running apps. Auto-record is paused."),
    GRAF_ENTRY(AutoRecordSaveErrorSuffix,
               " Выбор не сохранен. Предыдущая настройка продолжает действовать.",
               " Choice wasn't saved. Your previous setting remains active."),
    GRAF_ENTRY(AutoPromptShowFailed,
               "Не удалось показать предложение автозаписи. Начните запись вручную.",
               "Couldn't show the auto-record prompt. Start recording manually."),

    // AppMain Quit Confirmation, Problem Recording & Calendar Dialogs
    GRAF_ENTRY(QuitRecordingTitle, "Остановить запись и выйти?", "Stop recording and quit?"),
    GRAF_ENTRY(QuitRecordingBody,
               "Сейчас идет запись. Если закрыть GRAF, она остановится и сохранится на этом компьютере.",
               "A recording is in progress. Quitting GRAF will stop it and save it on this computer."),
    GRAF_ENTRY(QuitRecordingPrimary, "Остановить и выйти", "Stop & quit"),
    GRAF_ENTRY(QuitRecordingContinue, "Продолжить запись", "Keep recording"),
    GRAF_ENTRY(ProblemCardBody,
               "Откройте запись в GRAF, чтобы проверить ее сохранность и отправку.",
               "Open this recording in GRAF to check its local copy and upload status."),
    GRAF_ENTRY(SelectedRecordingDeleteStateChanged,
               "Состояние записи изменилось. Откройте запись и подтвердите удаление еще раз.",
               "Recording state changed. Reopen the recording and confirm deletion again."),
    GRAF_ENTRY(SelectedRecordingLocalUnavailable,
               "Локальная копия сейчас недоступна.",
               "Local copy is currently unavailable."),
    GRAF_ENTRY(SelectedRecordingCheckingStatus,
               "Состояние записи уточняется. Это не подтверждение ее отправки.",
               "Checking recording status. This doesn't confirm it was uploaded."),
    GRAF_ENTRY(SelectedRecordingTitle, "Выбранная запись", "Selected recording"),
    GRAF_ENTRY(SelectedRecordingTitleWithDetail, "Выбранная запись. {0}", "Selected recording. {0}"),
    GRAF_ENTRY(SelectedRecordingDeleteLocalButton, "Удалить локальную копию…", "Delete local copy…"),
    GRAF_ENTRY(SelectedRecordingDeleteLocalA11y,
               "Удалить локальную копию выбранной записи. Серверная запись не изменится.",
               "Delete the local copy of the selected recording. The server recording won't be affected."),
    GRAF_ENTRY(SelectedRecordingDeleteLocalTooltip,
               "Только локальная копия. Серверная запись не изменится.",
               "Local copy only. The server recording won't be affected."),
    GRAF_ENTRY(SelectedRecordingDeleteUpdateFailed,
               "Не удалось обновить состояние удаления. Проверьте очередь и Корзину Windows.",
               "Couldn't refresh deletion status. Check the queue and Recycle Bin."),
    GRAF_ENTRY(CalendarDialogRetryTitle, "Не удалось открыть встречу", "Couldn't open meeting"),
    GRAF_ENTRY(CalendarDialogAppFailedTitle,
               "Не удалось открыть приложение встречи",
               "Couldn't open meeting app"),
    GRAF_ENTRY(CalendarDialogRetryBody,
               "Проверьте подключение и повторите попытку. Если событие изменилось, обновите календарь.",
               "Check your connection and try again. If the event changed, refresh your calendar."),
    GRAF_ENTRY(CalendarDialogBrowserBody,
               "Открыть встречу в браузере? GRAF заново проверит ссылку.",
               "Open this meeting in your browser instead? GRAF will verify the link again."),
    GRAF_ENTRY(CalendarDialogRetryPrimary, "Повторить подключение", "Try again"),
    GRAF_ENTRY(CalendarDialogOpenBrowserPrimary, "Открыть в браузере", "Open in browser"),
    GRAF_ENTRY(ReminderActionMeetingChanged,
               "Встреча изменилась или запись уже идет. Проверьте календарь GRAF.",
               "The meeting changed or a recording is already active. Check the GRAF calendar."),
    GRAF_ENTRY(ReminderActionVerifyFailed,
               "Не удалось подтвердить встречу. Проверьте подключение и календарь GRAF.",
               "Couldn't verify the meeting. Check your connection and the GRAF calendar."),

    // Plural Forms
    GRAF_ENTRY(PluralSecondsOne, "{0} секунда", "{0} second"),
    GRAF_ENTRY(PluralSecondsFew, "{0} секунды", "{0} seconds"),
    GRAF_ENTRY(PluralSecondsMany, "{0} секунд", "{0} seconds"),
    GRAF_ENTRY(PluralRecordingsOne, "{0} запись", "{0} recording"),
    GRAF_ENTRY(PluralRecordingsFew, "{0} записи", "{0} recordings"),
    GRAF_ENTRY(PluralRecordingsMany, "{0} записей", "{0} recordings"),
    GRAF_ENTRY(PluralMinutesOne, "{0} минута", "{0} minute"),
    GRAF_ENTRY(PluralMinutesFew, "{0} минуты", "{0} minutes"),
    GRAF_ENTRY(PluralMinutesMany, "{0} минут", "{0} minutes"),
};

#undef GRAF_ENTRY

static_assert(sizeof(kCatalog) / sizeof(kCatalog[0]) == static_cast<std::size_t>(StringId::Count),
              "kCatalog must match StringId::Count");

constexpr bool catalogIndicesAligned() noexcept {
    for (std::size_t i = 0; i < static_cast<std::size_t>(StringId::Count); ++i) {
        if (kCatalog[i].id != static_cast<StringId>(i)) return false;
    }
    return true;
}

static_assert(catalogIndicesAligned(), "kCatalog entries must align 1:1 with StringId enum order");

std::string normalizeTagAscii(std::string_view tag) noexcept {
    std::size_t begin = 0;
    std::size_t end = tag.size();
    while (begin < end && std::isspace(static_cast<unsigned char>(tag[begin]))) ++begin;
    while (end > begin && std::isspace(static_cast<unsigned char>(tag[end - 1]))) --end;
    std::string out;
    out.reserve(end - begin);
    for (std::size_t i = begin; i < end; ++i) {
        const unsigned char c = static_cast<unsigned char>(tag[i]);
        if (c == '_') {
            out.push_back('-');
        } else if (c >= 'A' && c <= 'Z') {
            out.push_back(static_cast<char>(c - 'A' + 'a'));
        } else {
            out.push_back(static_cast<char>(c));
        }
    }
    return out;
}

std::string normalizeWideTagAscii(std::wstring_view tag) noexcept {
    std::size_t begin = 0;
    std::size_t end = tag.size();
    while (begin < end && (tag[begin] == L' ' || tag[begin] == L'\t' || tag[begin] == L'\r' || tag[begin] == L'\n')) {
        ++begin;
    }
    while (end > begin && (tag[end - 1] == L' ' || tag[end - 1] == L'\t' || tag[end - 1] == L'\r' || tag[end - 1] == L'\n')) {
        --end;
    }
    std::string out;
    out.reserve(end - begin);
    for (std::size_t i = begin; i < end; ++i) {
        const wchar_t c = tag[i];
        if (c > 0x7f) return {};
        if (c == L'_') {
            out.push_back('-');
        } else if (c >= L'A' && c <= L'Z') {
            out.push_back(static_cast<char>(c - L'A' + L'a'));
        } else {
            out.push_back(static_cast<char>(c));
        }
    }
    return out;
}

template <class CharT>
std::basic_string<CharT> applyPlaceholders(std::basic_string_view<CharT> pattern,
                                           std::initializer_list<std::basic_string_view<CharT>> args) {
    std::vector<std::basic_string_view<CharT>> values(args.begin(), args.end());
    std::basic_string<CharT> result;
    result.reserve(pattern.size() + 16);
    for (std::size_t i = 0; i < pattern.size();) {
        if (pattern[i] == static_cast<CharT>('{')) {
            std::size_t j = i + 1;
            std::size_t index = 0;
            bool hasDigits = false;
            while (j < pattern.size() && pattern[j] >= static_cast<CharT>('0') && pattern[j] <= static_cast<CharT>('9')) {
                hasDigits = true;
                index = index * 10 + static_cast<std::size_t>(pattern[j] - static_cast<CharT>('0'));
                ++j;
            }
            if (hasDigits && j < pattern.size() && pattern[j] == static_cast<CharT>('}') && index < values.size()) {
                result.append(values[index].data(), values[index].size());
                i = j + 1;
                continue;
            }
        }
        result.push_back(pattern[i]);
        ++i;
    }
    return result;
}

} // namespace

std::filesystem::path AppLocaleStore::defaultStoragePath() {
#ifdef _WIN32
    PWSTR raw = nullptr;
    if (FAILED(SHGetKnownFolderPath(FOLDERID_LocalAppData, KF_FLAG_DEFAULT, nullptr, &raw)) || raw == nullptr) {
        return {};
    }
    std::filesystem::path root(raw);
    CoTaskMemFree(raw);
    return root / L"GRAF" / L"app-locale.txt";
#else
    return {};
#endif
}

AppLocaleStore::AppLocaleStore(std::filesystem::path storagePath)
    : storagePath_(std::move(storagePath)) {
    if (const auto loaded = load(storagePath_)) {
        preference_ = *loaded;
        loaded_ = true;
    }
}

void AppLocaleStore::set(AppLocalePreference preference) {
    preference_ = preference;
    loaded_ = true;
    persist();
}

std::optional<AppLocalePreference> AppLocaleStore::load(const std::filesystem::path& path) {
    if (path.empty()) return std::nullopt;
    std::error_code ec;
    const auto status = std::filesystem::symlink_status(path, ec);
    if (ec || std::filesystem::is_symlink(status) || !std::filesystem::is_regular_file(status)) {
        return std::nullopt;
    }
    const auto size = std::filesystem::file_size(path, ec);
    if (ec || size == 0 || size > kMaxLocaleFileBytes) return std::nullopt;

    std::ifstream input(path, std::ios::binary);
    if (!input.is_open()) return std::nullopt;
    std::string raw(static_cast<std::size_t>(size), '\0');
    input.read(raw.data(), static_cast<std::streamsize>(size));
    raw.resize(static_cast<std::size_t>(input.gcount()));

    std::optional<AppLocale> parsedLocale;
    std::optional<AppLocaleMode> parsedMode;
    std::size_t cursor = 0;
    while (cursor < raw.size()) {
        std::size_t end = raw.find('\n', cursor);
        if (end == std::string::npos) end = raw.size();
        std::string_view line(raw.data() + cursor, end - cursor);
        if (!line.empty() && line.back() == '\r') line.remove_suffix(1);
        cursor = end < raw.size() ? end + 1 : raw.size();
        if (line.empty()) continue;
        const auto eq = line.find('=');
        if (eq == std::string_view::npos) return std::nullopt;
        const auto key = line.substr(0, eq);
        const auto value = line.substr(eq + 1);
        if (key == "locale") {
            parsedLocale = AppStrings::ParseExplicitLocale(value);
            if (!parsedLocale) return std::nullopt;
        } else if (key == "mode") {
            parsedMode = AppStrings::ParseLocaleMode(value);
            if (!parsedMode) return std::nullopt;
        } else {
            return std::nullopt;
        }
    }
    if (!parsedLocale || !parsedMode) return std::nullopt;
    return AppLocalePreference{*parsedLocale, *parsedMode};
}

void AppLocaleStore::persist() const {
    if (storagePath_.empty()) return;
    const std::string serialized =
        std::string("mode=") + std::string(AppStrings::LocaleModeToken(preference_.mode)) + "\n" +
        "locale=" + std::string(AppStrings::LocaleTagUtf8(preference_.locale)) + "\n";
    (void)AtomicFileStore::write(storagePath_, serialized, kMaxLocaleFileBytes);
}

namespace AppStrings {

void SetLocale(AppLocale locale) noexcept {
    g_locale.store(locale, std::memory_order_relaxed);
}

AppLocale GetLocale() noexcept {
    return g_locale.load(std::memory_order_relaxed);
}

void SetLocaleMode(AppLocaleMode mode) noexcept {
    g_localeMode.store(mode, std::memory_order_relaxed);
}

AppLocaleMode GetLocaleMode() noexcept {
    return g_localeMode.load(std::memory_order_relaxed);
}

void Initialize(const AppLocaleStore& store) noexcept {
    if (store.hasSavedPreference() && store.preference().mode == AppLocaleMode::Manual) {
        SetLocaleMode(AppLocaleMode::Manual);
        SetLocale(store.preference().locale);
    } else {
        SetLocaleMode(AppLocaleMode::Auto);
        SetLocale(DetectSystemLocale());
    }
}

AppLocale ResolveSystemLocale(std::wstring_view tag) noexcept {
    const auto normalized = normalizeWideTagAscii(tag);
    if (normalized.empty()) return AppLocale::Ru;
    if (normalized == "ru" || normalized.rfind("ru-", 0) == 0) return AppLocale::Ru;
    return AppLocale::En;
}

AppLocale ResolveSystemLocale(std::string_view tag) noexcept {
    const auto normalized = normalizeTagAscii(tag);
    if (normalized.empty()) return AppLocale::Ru;
    if (normalized == "ru" || normalized.rfind("ru-", 0) == 0) return AppLocale::Ru;
    return AppLocale::En;
}

AppLocale DetectSystemLocale() noexcept {
#ifdef _WIN32
    ULONG numLanguages = 0;
    ULONG bufferSize = 0;
    if (GetUserPreferredUILanguages(MUI_LANGUAGE_NAME, &numLanguages, nullptr, &bufferSize) &&
        bufferSize > 1) {
        std::wstring buffer(bufferSize, L'\0');
        if (GetUserPreferredUILanguages(MUI_LANGUAGE_NAME, &numLanguages, buffer.data(), &bufferSize) &&
            numLanguages > 0 && buffer[0] != L'\0') {
            return ResolveSystemLocale(std::wstring_view(buffer.c_str()));
        }
    }
    wchar_t name[LOCALE_NAME_MAX_LENGTH]{};
    if (GetUserDefaultLocaleName(name, LOCALE_NAME_MAX_LENGTH) > 0) {
        return ResolveSystemLocale(std::wstring_view(name));
    }
    return AppLocale::Ru;
#else
    return AppLocale::Ru;
#endif
}

bool isValidLocaleTagSyntax(std::string_view normalized) noexcept {
    if (normalized.empty() || normalized.size() > 35) return false;
    if (normalized.front() == '-' || normalized.back() == '-') return false;
    bool prevHyphen = false;
    for (const char ch : normalized) {
        const bool isAlpha = ch >= 'a' && ch <= 'z';
        const bool isDigit = ch >= '0' && ch <= '9';
        if (ch == '-') {
            if (prevHyphen) return false;
            prevHyphen = true;
            continue;
        }
        if (!isAlpha && !isDigit) return false;
        prevHyphen = false;
    }
    return true;
}

std::optional<AppLocale> ParseExplicitLocale(std::string_view tag) noexcept {
    const auto normalized = normalizeTagAscii(tag);
    if (!isValidLocaleTagSyntax(normalized)) return std::nullopt;
    if (normalized == "ru" || normalized.rfind("ru-", 0) == 0) return AppLocale::Ru;
    if (normalized == "en" || normalized.rfind("en-", 0) == 0) return AppLocale::En;
    return std::nullopt;
}

std::optional<AppLocale> ParseExplicitLocale(std::wstring_view tag) noexcept {
    const auto normalized = normalizeWideTagAscii(tag);
    if (!isValidLocaleTagSyntax(normalized)) return std::nullopt;
    if (normalized == "ru" || normalized.rfind("ru-", 0) == 0) return AppLocale::Ru;
    if (normalized == "en" || normalized.rfind("en-", 0) == 0) return AppLocale::En;
    return std::nullopt;
}

std::optional<AppLocaleMode> ParseLocaleMode(std::string_view token) noexcept {
    const auto normalized = normalizeTagAscii(token);
    if (normalized == "auto") return AppLocaleMode::Auto;
    if (normalized == "manual") return AppLocaleMode::Manual;
    return std::nullopt;
}

std::wstring_view LocaleTag(AppLocale locale) noexcept {
    return locale == AppLocale::En ? L"en-US" : L"ru-RU";
}

std::string_view LocaleTagUtf8(AppLocale locale) noexcept {
    return locale == AppLocale::En ? "en-US" : "ru-RU";
}

std::string_view LanguageCodeUtf8(AppLocale locale) noexcept {
    return locale == AppLocale::En ? "en" : "ru";
}

std::string_view LocaleModeToken(AppLocaleMode mode) noexcept {
    return mode == AppLocaleMode::Manual ? "manual" : "auto";
}

std::wstring_view EffectiveLocaleTag() noexcept {
    return LocaleTag(GetLocale());
}

std::string_view EffectiveLocaleTagUtf8() noexcept {
    return LocaleTagUtf8(GetLocale());
}

std::wstring_view Text(StringId id) noexcept {
    return Text(id, GetLocale());
}

std::wstring_view Text(StringId id, AppLocale locale) noexcept {
    const auto index = static_cast<std::size_t>(id);
    if (index >= static_cast<std::size_t>(StringId::Count)) return {};
    const auto& entry = kCatalog[index];
    return locale == AppLocale::En ? entry.en : entry.ru;
}

std::string_view TextUtf8(StringId id) noexcept {
    return TextUtf8(id, GetLocale());
}

std::string_view TextUtf8(StringId id, AppLocale locale) noexcept {
    const auto index = static_cast<std::size_t>(id);
    if (index >= static_cast<std::size_t>(StringId::Count)) return {};
    const auto& entry = kCatalog[index];
    return locale == AppLocale::En ? entry.enUtf8 : entry.ruUtf8;
}

std::wstring Format(StringId id, std::initializer_list<std::wstring_view> args) {
    return Format(id, GetLocale(), args);
}

std::wstring Format(StringId id, AppLocale locale, std::initializer_list<std::wstring_view> args) {
    return applyPlaceholders<wchar_t>(Text(id, locale), args);
}

std::string FormatUtf8(StringId id, std::initializer_list<std::string_view> args) {
    return FormatUtf8(id, GetLocale(), args);
}

std::string FormatUtf8(StringId id, AppLocale locale, std::initializer_list<std::string_view> args) {
    return applyPlaceholders<char>(TextUtf8(id, locale), args);
}

PluralForm PluralCategory(std::uint64_t count, AppLocale locale) noexcept {
    if (locale == AppLocale::En) {
        return count == 1 ? PluralForm::One : PluralForm::Many;
    }
    const auto mod100 = count % 100;
    const auto mod10 = count % 10;
    if (mod100 >= 11 && mod100 <= 14) return PluralForm::Many;
    if (mod10 == 1) return PluralForm::One;
    if (mod10 >= 2 && mod10 <= 4) return PluralForm::Few;
    return PluralForm::Many;
}

std::wstring Plural(std::uint64_t count, StringId one, StringId few, StringId many) {
    return Plural(count, GetLocale(), one, few, many);
}

std::wstring Plural(std::uint64_t count, AppLocale locale, StringId one, StringId few, StringId many) {
    const auto form = PluralCategory(count, locale);
    const StringId chosen = form == PluralForm::One ? one : form == PluralForm::Few ? few : many;
    const auto digits = std::to_wstring(count);
    return Format(chosen, locale, {digits});
}

std::string PluralUtf8(std::uint64_t count, StringId one, StringId few, StringId many) {
    return PluralUtf8(count, GetLocale(), one, few, many);
}

std::string PluralUtf8(std::uint64_t count, AppLocale locale, StringId one, StringId few, StringId many) {
    const auto form = PluralCategory(count, locale);
    const StringId chosen = form == PluralForm::One ? one : form == PluralForm::Few ? few : many;
    const auto digits = std::to_string(count);
    return FormatUtf8(chosen, locale, {digits});
}

std::wstring FormatTrayTooltip(std::wstring_view status, AppLocale locale) {
    std::wstring result;
    if (status.empty()) {
        result = L"GRAF";
    } else {
        result = L"GRAF — ";
        result.append(status.data(), status.size());
    }
    if (result.size() > kTrayTooltipMaxChars) {
        result.resize(kTrayTooltipMaxChars);
    }
    (void)locale;
    return result;
}

} // namespace AppStrings

} // namespace graf::windows
