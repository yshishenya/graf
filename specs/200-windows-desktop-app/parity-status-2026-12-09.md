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
| Напоминания о встречах | `Shell/MeetingReminderModel.*`, `MeetingReminderPresenter.*` | `NativeCalendarDialogTests` и календарные тесты | подсказка панели записи и её защищённый повтор — T104 |
| Карточка итога/короткой записи | `Shell/RecordingNoticePresenter.*`, `RecordingOutcomeText.*` | `AppMainProblemUiLaunch` | приёмка T105 |
| Календарное «Подключиться» | `Shell/CalendarJoinOperation.*`, `CalendarLauncher` | `CalendarJoin*Tests`, `NativeCalendarJoinTransportTests` | приёмка T119/T121 |
| Размер и положение окна | `Shell/MainWindowPlacement.*` | `MainWindowPlacementTests`, `NativeMainWindowPlacementTests` | приёмка T125 |
| Сохранение экспорта | `Web/ExportSavePanel.*`, `ExportSaveCommit.*` | `NativeExportSaveCommitTests` | приёмка T123 |
| Проверка обновлений | `Shell/WindowsAppUpdateController.*` | тесты контроллера | утверждённый канал (T112, T139) |
| Предупреждение о месте | `Recording/NativeCapture.h`, `RecordingOutcomeText.cpp` | `AppMainStorageWarningUiLaunch` | приёмка T127 |
| Трей: Start/Settings/выход | `Shell/WindowsTray.*` | UI-запуски AppMain | приёмка T111 |
| Установка, обновление, откат | `Installer/*`, полоса `windows-tester-build` | smoke пакета | публичная подпись (T138/T139) |

## Что действительно отсутствует

**Очистка локального кэша по F296: команда и входы (T130–T132).** Read-only
часть уже есть: `DesktopHttpTransport::localCacheProof()` и
`localCacheProofEligibility()`, `ProtectedUploadQueueValue::canInspectLocalCache()`,
разбор `CustodyLocalCacheProof` в `Storage/ProtectedCustodyMetadata.cpp`.
T128 записан как implementation ready, T129 — как структурно реализованный
кодек. Чего нет: одна команда удаления WAV через существующий worker/leases
(T130), ручной вход «Освободить место» с подтверждением и настройкой
локального кэша (T131), ограниченное автоматическое вытеснение (T132) и
приёмка (T133).

**Подсказка панели записи из календаря (T104).** Уточнение от 2026-11-08
оставляет здесь именно реализацию, а не приёмку: подсказка с
`record_prompt_state` и `record_prompt_due_at`, пересечение встреч и три
значения решения о контексте, затем нативная панель, защищённое сохранение
решения и сопоставление. Порядок A → B → B2c…B2c.4 записан в `tasks.md`.

Очистка кэша — самый опасный из оставшихся блоков: это удаление записей
пользователя. Поэтому он идёт по порядку T128 → T133, с failure-injection и
без «быстрого» прохода; перед исходниками нужны актуальные analyze и issue
sync.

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

По коду Windows догнал macOS в большинстве пользовательских сценариев. Два
места остаются именно реализацией, а не приёмкой: команда удаления локального
кэша с ручным и автоматическим входом (T130–T132) и подсказка панели записи
из календаря (T104). Остальные открытые задачи — приёмка на реальной машине,
публичная подпись и мелкая уборка пакета. «Догнать» дальше означает закрыть
эти два блока и собрать установочные доказательства, а не переписывать
существующие экраны.
