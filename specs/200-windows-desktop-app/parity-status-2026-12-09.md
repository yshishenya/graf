# Паритет Windows с macOS: фактическое состояние — 2026-12-09

Документ отвечает на вопрос «что осталось, чтобы Windows догнал macOS».
Он не заменяет [матрицу паритета](parity-matrix.md) и приёмку: здесь только
сверка кода и задач на `master` `c0344928`, с указанием, где код уже есть, а
где остаётся приёмка или отдельная функциональная работа.

## Как читать

- **Код есть** — исходники и автотесты существуют в `apps/windows`; это не
  доказательство поведения на установленном пакете и не приёмка.
- **Нужна приёмка** — задача открыта из-за отсутствия установочных, аппаратных
  или живых доказательств, а не из-за отсутствия реализации.
- **Нет реализации** — отдельный функциональный блок, которого у Windows пока
  нет.

## Сверка по областям

| Область macOS | Код Windows | Автотесты | Что осталось |
| --- | --- | --- | --- |
| Record/Pause/Resume/Stop, приватная пауза | `Capture/WindowsCaptureSessionController.*` | `CaptureFaultStateTests`, `AudioNormalizerTests` (privacy prefix/resampler) | физический x64 и живая приёмка (T071, T120) |
| Захват WASAPI, системный звук + микрофон | `Audio/WasapiCaptureWorker.*`, `Audio/RecordingAudioTimeline.*` | портируемая полоса, `NativeCaptureStartupTests` | живой захват на железе (T071, T094–T096) |
| AEC3 и временная шкала | `Native/GrafAEC3/*` | сборка AEC3 и `ValidateGrafAEC3` | аппаратная матрица (T063/T071) |
| Локальный пакет v5 | `Recording/V5LocalRecordingWriter.*`, `LocalRecordingPackage.*` | `ProtectedCustody*Tests`, `NativeCaptureStorageIntegrationTests` | установленный пакет (T097, T118) |
| Защищённое хранение | `Storage/ProtectedCustody*.cpp` | `ProtectedPackedCustodyCodecTests`, `NativeCustodyProtectionFailureTests` | приёмка T118 |
| Очередь загрузки и сеть | `Upload/DesktopUploadQueueService.*`, `DesktopHttpTransport.*` | `DesktopUploadQueueV2Tests`, `DesktopUploadRecoveryTests` | живой вход и сервер (T083, T088) |
| Кабинет и маршруты | `Web/WebViewRoutePolicy.*`, `WebView2Host.*` | `WebViewRoutePolicyTests`, `WebView2HostLifecycleTests` | установленный пакет (T097) |
| Профильное меню, крестик и выход | `Shell/ShellClosePolicy.h`, `Shell/WindowsTray.*` | `AppMainShellCloseUiLaunch` | живая приёмка (T108) |
| Мост настройки/удаление | `Web/WebViewBridge.*`, `NativeSettingsBridge.*` | `WebViewBridgeEnvelopeTests`, `NativeSettingsBridgeTests` | живая приёмка (T109) |
| Автозапись и подсказка | `MeetingDetection/AutomaticRecordingPolicy.*`, `Shell/AutomaticRecordingPrompt.*` | `AutomaticRecordingPromptTests` | живое срабатывание (T082 закрыта, T113 открыта) |
| Напоминания о встречах | `Shell/MeetingReminderModel.*`, `MeetingReminderPresenter.*` | `NativeCalendarDialogTests` и календарные тесты | приёмка T104 |
| Карточка итога/короткой записи | `Shell/RecordingNoticePresenter.*`, `RecordingOutcomeText.*` | `AppMainProblemUiLaunch` | приёмка T105 |
| Календарное «Подключиться» | `Shell/CalendarJoinOperation.*`, `CalendarLauncher` | `CalendarJoin*Tests`, `NativeCalendarJoinTransportTests` | приёмка T119/T121 |
| Размер и положение окна | `Shell/MainWindowPlacement.*` | `MainWindowPlacementTests`, `NativeMainWindowPlacementTests` | приёмка T125 |
| Сохранение экспорта | `Web/ExportSavePanel.*`, `ExportSaveCommit.*` | `NativeExportSaveCommitTests` | приёмка T123 |
| Проверка обновлений | `Shell/WindowsAppUpdateController.*` | тесты контроллера | утверждённый канал (T112, T139) |
| Предупреждение о месте | `Recording/NativeCapture.h`, `RecordingOutcomeText.cpp` | `AppMainStorageWarningUiLaunch` | приёмка T127 |
| Трей: Start/Settings/выход | `Shell/WindowsTray.*` | UI-запуски AppMain | приёмка T111 |
| Установка, обновление, откат | `Installer/*`, полоса `windows-tester-build` | smoke пакета | публичная подпись (T138/T139) |

## Что действительно отсутствует

**Очистка локального кэша по F296 (T128–T132).** У macOS есть «Освободить
место», автоматическое вытеснение и безопасное удаление WAV. В Windows есть
серверное подтверждение очистки (`Upload/DesktopLocalPurgeService.*`,
`Storage/ProtectedCustodyMetadata.*`), но нет полного локального пути:
свежее read-only подтверждение права на удаление (T128), частичное состояние
пакета и квитанция (T129), сама команда удаления WAV (T130), ручной и
автоматический вход в неё (T131, T132) и приёмка (T133).

Это единственный крупный функциональный блок, которого у Windows нет. Он же
самый опасный: удаление записей пользователя. Поэтому он делается по
порядку T128 → T133, с failure-injection и без «быстрого» прохода.

## Что осталось за пределами кода

1. **Аппаратная и установочная приёмка** (T063, T071, T083, T087, T088, T097,
   T104, T105, T110, T112, T118, T124–T133): нужен физический Windows x64 с
   двумя источниками звука и учётной записью. Виртуальная машина это не
   заменяет.
2. **Публичный выпуск** (T124, T138, T139, T141): сертификат подписи,
   утверждённый `Publisher`, канал `rec.2brain.pro/static/public/downloads/windows/`.
   Кнопка на сайте уже готова и включается манифестом.
3. **Мелкая уборка пакета** (T137): лишний `System.Core.dll`.

## Вывод

По коду Windows догнал macOS во всех пользовательских сценариях, кроме очистки
локального кэша. Оставшиеся открытые задачи — это приёмка на реальной машине,
публичная подпись и один функциональный блок. «Догнать» дальше означает:
закрыть T128–T132 и собрать установочные доказательства на железе, а не
переписывать уже существующие экраны.
