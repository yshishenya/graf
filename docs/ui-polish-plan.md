# Поэкранный план полировки интерфейса GRAF (Web, macOS, Windows)

Дата составления: `2026-12-20`
Ветка: `scoped/ui-simplification-pass` (на базе актуального `origin/master` @ `232ccdb5f`)
Режим работы: `scoped` lane ([spec-kit-flow.md](agent-guidance/spec-kit-flow.md), снятие запрета на инфраструктуру `#8464`, чистка `#8463`, Конституция `7.2.0`).

---

## 1. Выводы clean-room реверс-инжиниринга Krisp (`app.asar` и наблюдаемый UI)

1. **Единая архитектура поверхностей:** основной кабинет в эталонном десктопном решении представляет собой единый встроенный веб-интерфейс (`~1320x800`, минимум `280x360`), связанный с нативной оболочкой узким каналом событий. Нативными остаются только компактные системные поверхности: меню трея (`~360x366` macOS / `~360x408` Windows), компактный виджет, мини-индикатор активной записи, неактивирующаяся карточка напоминания (чтобы не перехватывать фокус во время звонка) и окно настроек.
2. **Спокойная палитра и плотность:** темная шкала с мягким шагом без резких границ (`#0F1011` -> `#1C1F20` -> `#242729` -> `#2E3133` -> `#3A3D3F`), светлая (`#F5F5F5` / `#FEFEFE` / `#EDEDEE`), акцент фиолетовый (`#614EFA` / `#B4ABFD`). Внутри настроек — плоские списки с разделителями в 1 px, прогрессивный отступ зависимых опций, минимум рамок и раскрытий.
3. **Ключевые паттерны UX/UI/IA/CX:**
   - **Список встреч:** блок ближайших встреч по умолчанию компактен (1 строка без навязанных карточек, настройки показа внутри кнопки-поповера списка), чистые заголовки строк со встроенной длительностью (`7м`, `42м`) без дублирования времени/даты в названии, чекбокс и быстрые действия появляются по наведению/фокусу, сортировка логически сгруппирована.
   - **Карточка встречи:** режим фокусировки (левая панель скрыта, кнопка `< Назад`), читаемая колонка `~680 px`, заголовок без заметной рамки, одна мета-строка, единый переключатель вкладок `Итоги (+ выбор формата)` | `Мои заметки/Детали` | `Расшифровка` + `Копировать` + объединенный поповер `Поделиться | Экспорт` вместо нескольких диалогов; плеер и дорожки спикеров раскрываются к `Расшифровке`, в свернутом виде — цветная шкала речи (`F256`).
   - **Разделение прав доступа в нативе:** четкое деление на микрофон и системный звук на обеих настольных ОС.

---

## 2. Неприкасаемые продуктовые границы и инварианты

- **Конституция `7.2.0` и [product-gates.md](agent-guidance/product-gates.md):** clean-room разбор только для понимания UX/UI/IA/CX; запрещены копирование кода, ассетов, логотипов, приватных API сторонних продуктов, обход ограничений и секреты в репозитории/логах.
- **Захват аудио и автозапись:** видимое ручное управление (Старт/Стоп, Пауза/Микрофон), никакого скрытого фонового старта без правил, 8-секундный отсчет автозаписи с паузой при наведении/фокусе, «Запомнить выбор» сохраняет правило только при явном выборе.
- **Удаление (`BOUNDED_DELETE_COPY`):** правдивость границ контроля GRAF, сохранение журнала `Generation Call` / `Langfuse` / `Temporal` в админке и отчетах удаления, короткий диалог удаления в карточке (`test_detail_delete_dialog_is_brief_and_preserves_confirmation_form`), локальная очистка `LocalCacheCleanupService` затрагивает строго только `meeting-transcription.wav` с проверкой `DesktopServerProof` и SHA-256.
- **Веб-контракты и копирайт:** гостевое приветствие `F292`, свернутая цветная шкала спикеров `F256`, правила биллинга `F280`/`F306` (раскрытия и правовые дисклеймеры доступны при закрытом `<details>`), отсутствие буквы «е» с двумя точками в UI Web/macOS/Windows и документации.
- **Единственное приложение macOS:** все локальные сборки и проверки только через `/Applications/GRAF Dev.app` (`dev-harness.sh`, `GRAF_APP_CHANNEL=dev`, `pro.2brain.graf.dev`), никогда не запускать копии в `/tmp` или через `swift run`.

---

## 3. Пройденный задел (готово)

- [x] **W0.1** Конституция обновлена до `7.2.0` (`22ec77fcc`), раздел `UX Reference Fidelity` в [product-gates.md](agent-guidance/product-gates.md) синхронизирован.
- [x] **W0.2** Волна 1 базового упрощения и чистки (`6a43670c3`, `e3dd36473`, `a497bca7b`) и влит свежий `origin/master` (`232ccdb5f`, включая `#8463`, `#8464`, `#8468`, `#8469`, `#8470`).
- [x] **W0.3 (Пакет 1 багов веба, `0c338e5cc`):** исправлены `summary-sharing.js` (`pointerdown` поверх `GRAFConfirm` + `Escape` подсказок), `playback-comments.js`/`.css` (список при наличии комментариев, `Escape` на `document`, сетка `.playback-comment-count` и `.timestamp`), `b0-shell-chrome.js` и `30-meeting-list-init.js` (приоритет `Escape` и автозакрытие сортировки), `d0-detail-actions.js` (WebKit fallback копирования), `60-summary-formats.js` (`dispose()` очереди и закрытие меню), `queries.py`/`rendering.py` (`source_sync_by_id` и метастрока ближайших встреч без ведущей точки).

---

## 4. Этап 1 — Полировка, упрощение и рефакторинг Web (`apps/server/`)

Двигаемся строго экран за экраном:

- [x] **W1. Публичная читалка и браузерное копирование (`public-sharing` / `shared_meeting_*`)**
  - Починено падение [public-sharing.test.cjs](../apps/server/tests/browser/public-sharing.test.cjs) (порядок раскрытия дорожек спикеров перед `target24(track)` и отсутствие перекрытия слоев в `.speaker-timeline-shell.is-collapsed`).
  - Добавлен fallback копирования (`textarea` + `execCommand`) в `public-sharing.js`.
  - Выровнен внешний вид `public_summary_shell.html` + `shared_meeting_summary_content.html` (шапка `.public-reader__header` и читаемая колонка без лишних рамок, сохранены DOM-контракты `test_recording_share_ui_contract.py` и F292 в `shared_meeting_reader.html`).
  - Добавлен прямой Playwright-тест клика мыши (`pointerdown` + `click`) по `GRAFConfirm` поверх `#meeting-share-dialog`.

- [x] **W2. Каркас, навигация, загрузка JS/CSS и меню профиля (`base.html`, `sections.html`, `b0-shell-chrome.js`, `cabinet.css`)**
  - Добавлен `asset_profile` в `base.html`: профиль `cabinet` не грузит `public-sharing.js`, а профили `public_reader`, `public_summary` и `auth` отсекают лишние скрипты/стили (`cabinet.js` и `user-time.js` сохранены там, где нужны общим контролам и контрактам).
  - Сокращены дублирующиеся правила и удалены мертвые `.auth-planned*` / дублирующиеся `.public-reader` правила в `cabinet.css`.
  - Добавлена поддержка `windows` в `account_device_view` / `_session_client` (`view_models.py`), чтобы устройства Windows отображались как `Windows` / `GRAF для Windows` наравне с macOS; из меню профиля убран дублирующийся пункт «Настройки» (`sections.html`, `test_cabinet_web_shell.py`), так как раздел остается доступным в основной и мобильной навигации.
  - Удален легаси `POST /desktop/meetings` logout workaround (`desktop.py`, `dependencies.py`, `account_merge.py`, `rendering.py`), все формы и связанные контракты переведены на `/logout` (allowlist `/logout` добавлен в `DesktopCabinetRoutePolicy` и `WebViewRoutePolicy`). Удаление выполнено по явному решению владельца от 2026-12-20 («старых клиентов нет»); выкладка сервера должна идти одновременно или после обновления macOS/Windows клиентов (вынесено в блок «Ждет владельца»). `expected_values` в `settings_save.py` оставлен (активно используется `settings-autosave.js`).

- [x] **W3. Главная — список встреч и блок `Ближайшие встречи` (`meeting_list_content.html`, `20/30-meeting-list*`, `80-calendar.js`, `view_models.py`, `rendering.py`)**
  - Убрано дублирование даты/времени в `display_title` для безымянных встреч (`recording_display_title(..., include_recording_time=False)` возвращает `"Запись без названия"` -> в списке `"Запись"` без повтора времени) и добавлена компактная плашка длительности (`tabular-nums`, `.meeting-duration`).
  - Сортировка сгруппирована логически (`<optgroup>` по дате/обновлению и длительности/названию), пагинация сверх 50 встреч («Показать еще») проверена.
  - В `80-calendar.js` сохранен контракт обновления, добавлен пропуск перестройки DOM при неизменной разметке, сохранено пользовательское состояние открытого `<details data-calendar-live>` и отфильтрован частый `visibilitychange` (< 5 с).

- [x] **W4. Карточка встречи, фокус-режим, плеер и `Поделиться | Экспорт` (`meeting_detail_content.html`, `meeting_share.html`, `meeting_governance.html`, `50/60/70/c0/d0-*.js`)**
  - Спокойная широкая колонка чтения (`720 px`), негромкие метаданные и легкий `< Назад` с сохранением фильтров/сортировки списка (`initMeetingListReturn`), редактирование заголовка без лишней рамки.
  - Единый блок действий `Поделиться` + `Еще` (`Экспорт и файлы…`, `Сведения`, `Повторно обработать`, `Удалить`).
  - Защита `refreshProcessingDetailContentOnce()` (`50-detail-and-processing.js`) от сноса открытых диалогов (включая сиблинг `.detail-playback` и открытые `<dialog>`), редактирования заголовка и форм переименования спикера выполняется до остановки опроса и паузы аудио; в `c0-detail-recovery.js` добавлены `AbortController`, таймаут 12 с, отмена опроса при скрытой вкладке и тихий пропуск намеренного `AbortError`.
  - В `60-summary-formats.js` возврат фокуса после редактирования формата привязан к `data-template-actions-id`, чтобы после обновления списка `loadTemplates()` фокус возвращался на видимый `<summary>`.

- [x] **W5. Настройки и Биллинг (`settings_*.html`, `billing_*.html`, `billing.py`, `settings.py`, `fair_use.py`)**
  - Навигация 9 разделов настроек (`account`, `referrals`, `billing`, `workspace`, `recording`, `summaries`, `calendar`, `notifications`, `fair-use`) проверена по контрактам `test_settings_view_models.py` и `test_settings_ui_contract.py`.
  - Разделы `/billing/usage`, `/billing/storage`, `/billing/payment-method`, `/billing/discounts` оставлены действующими по живым сценариям доплаты, карты и промокодов (`test_billing_merge_306`/`test_billing_clarity`/`test_billing_ui`).

- [x] **W6. Вход и публичные страницы (`auth/login.html`, `public/landing.html`, `public/download.html`)**
  - На экране входа и регистрации убран одиночный разделитель «или», когда провайдеры неактивны (`login.html`, `signup.html`); заглушки `planned_providers`/`SSO` скрыты через `_providers.html`.
  - Проверены `landing.html` и `download.html`: отображение Windows управляется реальными данными `show_windows`/`windows_release`/`windows_store`, контраст второстепенного текста в `landing.css` поднят до `rgba(255,255,255,.72)`.

---

## 5. Этап 2 — Полировка, рефакторинг и сборка macOS (`apps/macos/`)

Двигаемся экран за экраном по `/Applications/GRAF Dev.app`:

- [x] **M1. Снижение нагрузки на CPU/память и расцепление `ContentView` (`ContentView.swift`, `EmbeddedCabinetWebView.swift`)**
  - Вынесен `RecordingMetersModel` из `ContentView` внутрь `LiveRecordingMetersObservedView` в `CaptureControlViewCore.swift` (200-мс тики уровней звука больше не перерисовывают корневой `ContentView` и `DesktopMeetingShellView`).
  - В `EmbeddedCabinetWebView.Coordinator` добавлено сравнение `lastAppliedUpdateScript` и `lastAppliedLocalRecordingsScript` перед `evaluateJavaScript` с пропуском инъекций во время `navigationController.isLoading` (сброс на `didCommit` и `detachNavigationController`).
  - Опрос календаря в `CalendarTrayModel` и `MacOSAudioOwnershipLogStream` сохранены без ослабления существующих контрактных тестов трея и аудио-принадлежности.

- [x] **M2. Единое управление записью и инспектор (`DesktopMeetingShellView.swift`, `CaptureControlViewCore.swift`, `CaptureStatusItem.swift`)**
  - В `LocalCacheStatusCardView` отображается свободное место на диске, а проверки `CaptureControlV5Tests.testStorageWarningCopyCoversWarningAndCriticalDiskRisks` сохраняют контроль уровней `.warning`, `.critical` и `.mustDegradeOrStop` (убран лишний дублирующий `XCTAssertNotNil` без ослабления проверок).
  - Активный `muteTruthWarning` смягчен до спокойного `caption2`, состояние `.paused` сохраняет заметный `StatusNoteView`; `RecordingTitlebarHUD`, шестеренка настроек автозаписи в инспекторе (`CaptureControlV5Tests`) и идентификаторы `internaldrive` (`LocalCacheSurfaceTests`) сохранены по активным тестам.

- [x] **M3. Локальные копии — упрощение сценария (`LocalCacheSurfaceView.swift`, `DesktopMeetingShellView.swift`)**
  - Убран трехшаговый переход с закрытием панели (`pendingCleanupAfterPanel` + `DispatchQueue.main.async`): подтверждение `LocalCacheCleanupConfirmationView` открывается напрямую поверх `LocalCachePanelView` через `.sheet(item: $confirmPrompt)`, а результат очистки отображается внутри панели без дублирующего баннера снаружи; подписи копий приведены к `LocalCacheCleanupCopy`.

- [x] **M4. Трей, меню, уведомления и локальные настройки (`CalendarTray.swift`, `MeetingDetectionSettingsView.swift`, `DesktopNotificationPresenter.swift`, `DesktopCabinetRoutePolicy.swift`)**
  - Убраны принудительные `menu.cancelTracking()` при фоновых обновлениях состояния записи, истории уведомлений и календаря в `CalendarTray.swift`; пункт `"Мало места на Mac"` (`graf.menu.storage-warning`) открывает панель локального кэша через `AppLifecycleDelegate` и `DesktopMeetingShellView` с обновлением доступности.
  - Удалены 5 файлов самописного `NativeSettingsComboBox*` (4 файла реализации = 593 строки и файл тестов `NativeSettingsComboBoxTests.swift` = 633 строки; итого 1226 строк): заменены на нативный SwiftUI `Picker`, стандартный `TextField` поиска (кнопка очистки `32x32 pt` внутри строки минимальной высоты `32 pt`) и `MeetingDetectionSettingsView.matchesAppSearch` с тестом нормализации в `AppControlAccessibilityTests`. История уведомлений в меню трея компактно ограничена 5 последними записями (`CalendarTray.swift`, `DesktopNotificationTrayTests`).
  - В `LocalSettingsFallbackView` скрыты заглушечные вкладки кабинета (`filter(\.isAvailableLocally)`); подтверждено `Info.plist` с первым языком `ru` (`DevChannelPackagingTests`); маршрут `/logout` добавлен в `DesktopCabinetRoutePolicy.isLoginRoute` (`DesktopCabinetRoutePolicyTests`).

- [x] **M5. Вычистка легаси в `apps/macos/` («старых клиентов нет»)**
  - Удален кастомный стек `NativeSettingsComboBox` и мертвый селектор `openGrafMenu` в `AppLifecycleDelegate`.
  - Контрактно-защищенные модули и совместимости (`DesktopNotificationRetirement.run()` для `check_notification_retirement.py`, custody `v3`/`v4` и исторические манифесты в `RecordingDeletionLifecycleTests`/`DesktopUploadQueueTests`, `DiagnosticBundleCoreService`, `ProductTelemetryGateViewModel`, `DesktopCabinetLayoutPolicy`, `DesktopUploadQueueSummary`, `legacyEnglishDefaultMicrophoneName`) сохранены без ослабления существующих тестов.

---

## 6. Этап 3 — Синхронизация Windows и macOS (`apps/windows/` + `parity-matrix.md`)

Цель: интерфейсы, сценарии, подписи, статусы и структура экранов на Windows и macOS максимально одинаковы (с учетом нативных конвенций WinUI 3 vs AppKit):

- [x] **Win1. Декомпозиция и ресурсы (`AppMain.cpp`, `WindowChrome`, `GrafAppActivation`, `GrafAppWidgets`, `GrafAppSecondaryWindows`, `WindowsTray.cpp`, `ShellPalette`)**
  - Выполнено: в `AppMain.cpp` добавлено кэширование `(isDark, highContrast)` в `refreshShellPalette(isDark, force)` (принудительно только в `applyCabinetAppearance`, без перестройки 25 кистей XAML на 250-мс тике); в `WindowsTray::setState` добавлен диффинг по состоянию/тексту/регистрации, а периодическая `refreshTrayAvailability()` ограничена 5-сек интервалом; `applyWindowIcon(...)` добавлен к `playbackWindow_` и `updateWindow_`; в `ShellPalette.h` вынесены `ShellNoticePaletteTokens`, и `RecordingNoticePresenter.cpp` использует единые цвета `ShellPalette`.
  - Проведена декомпозиция `AppMain.cpp`: вынесены самостоятельные модули `Shell/WindowChrome.h/.cpp` (тема окна, высокий контраст, DWM и цвета системного заголовка), `App/GrafAppActivation.h/.cpp` (активации протокола, redirect в единственный экземпляр, пути хранения и выбор AEC3), `App/GrafAppWidgets.h/.cpp` (общие кисти палитры, стили текста, доступность, кнопки и карточки) и `App/GrafAppSecondaryWindows.h/.cpp` (построение UI окна обновлений и диалога разрешений) при полном сохранении срезов контрактных проверок в `RecordingIndicatorTests`, `WebView2HostLifecycleTests` и `prepare-appmain-problem-ui.mjs`.

- [x] **Win2. Паритет индикатора, полосы записи, titlebar-навигации и масштаба (`AppMain.cpp`, `Web/WorkspaceZoom.h/.cpp`, `Web/WebView2Host`, `RecordingIndicator.cpp`)**
  - Выполнено: в `recordingStrip_` исправлен контраст текста через `GrafAccentForegroundBrush` (и `COLOR_HIGHLIGHT` в режиме высокой контрастности), добавлена кнопка `Выключить микрофон` / `Включить микрофон` (`recordingStripPause_`, согласованная с `pauseButton_` по состоянию `recording`/`paused` и `privacyPending()`) и `Auto`-колонки; добавлено fail-closed подтверждение выхода из трея, `trayExitButton_` и веб-кабинета во время записи (`confirmQuitDuringRecording()` с нативным `MessageBoxW`-fallback при конфликте `ContentDialog`, без блокировки системного завершения; `RecordingIndicatorTests` обновлен под `confirmQuitDuringRecording()`).
  - Добавлена переносимая модель и хранилище масштаба `WorkspaceZoomPreference` / `WorkspaceZoomStore` (`0.8..2.0`, шаг `0.1`, по умолчанию `1.0`, с модульными тестами `WorkspaceZoomTests.cpp` в `CMakeLists.txt`), интеграция `WebView2Host::setWorkspaceZoom` и единая верхняя полоса `titleBar_` (с `ExtendsContentIntoTitleBar`, `SetTitleBar(titleBarDrag_)`, кнопками навигации `Назад`/`Вперед`/`Обновить`/`Встречи`, кнопками масштаба `-`/`100%`/`+` и горячими клавишами `Ctrl+=`/`Ctrl+-`/`Ctrl+0`) по паритету с macOS.

- [x] **Win3. Реальные настройки в WebView2 и паритет текстов (`AppMain.cpp`, `WebViewRoutePolicy.cpp`, `AutomaticRecordingPrompt.cpp`, `AutomaticRecordingPolicy.cpp`)**
  - Кнопка `Настроить автозапись` в инспекторе переведена на открытие `/desktop/settings/recording` в WebView2 при готовности кабинета (`webCabinetReachable()`), а на экран `localFallback_` добавлена кнопка `Локальные настройки` для гарантированного доступа без сети/входа; в `openNativeSettings()` редирект-алиас `/desktop/account/profile` заменен на прямой канонический URL `trustedOrigin() + "/desktop/settings/account"`.
  - В `WebViewRoutePolicy.cpp` разрешен `/logout` (`RouteKind::authRecovery`) по паритету с macOS (`WebViewRoutePolicyTests` обновлен и проверен).
  - Нативные офлайн-тексты приведены к паритету с macOS и Конституцией §II без буквы «е» с двумя точками: `«Записать»` (`AutomaticRecordingPromptTests.cpp`), объяснение паузы таймера по наведению, `"Микрофон выключен. Системный звук продолжает записываться."` (`AppMainStorageWarningUiLaunch.inc`), `"Уровни записи"`, уточненный текст `showPermissionOnboarding` для микрофона и аудиоустройства Windows. По решению владельца от 2026-12-20 название 8-секундного правила `ask` унифицировано как `«Спрашивать»` везде (включая `MeetingDetectionModels.swift`, `MeetingDetectionSettingsView.swift` и `MeetingDetectionPolicyTests.swift`), бренд везде — `GRAF` (убрана кириллическая форма на сервере и в шаблонах), а команды разделены на `«Выйти»` (логаут из аккаунта) и `«Закрыть GRAF»` (закрытие приложения, включая `CalendarTray.swift` и `AppMenuBuilder.swift`).

- [x] **Win4. Нативный выбор сохранения через COM `IFileSaveDialog` и трей (`ExportSavePanel.cpp`, `WindowsTray.cpp`)**
  - Выполнено: в `WindowsTray::showMenu` при состоянии `.failed` показывается `"Повторить запись"` (`kStartCommand`, паритет с `CalendarTray.swift`), сохранено до 50 пунктов истории (`RecordingIndicatorTests`), `setState` не перерисовывает иконку без изменения состояния.
  - 985-строчный кастомный `ExportSavePanel` на `IExplorerBrowser` заменен на компактную (~328 строк) реализацию поверх стандартного системного COM `IFileSaveDialog` с `IFileDialogEvents::OnFileOk` проверкой локального пути и имени через `ExportSaveCommit` (`validExportFilename`), безопасной отменой при смене документа/закрытии окна и поддержкой `retryAfter`.

- [x] **Win5. Вычистка легаси Windows и актуализация [parity-matrix.md](../specs/200-windows-desktop-app/parity-matrix.md)**
  - Убран исходящий редирект на `/desktop/account/profile` в `AppMain.cpp` (совместимость входящих ссылок в `WebViewRoutePolicy` сохранена), ежетикный пересчет кистей XAML, лишние `NIM_MODIFY` в простое и захардкоженные RGB уведомлений. Контрактно-тестируемые символы совместимости (`WebView2Host::setLocalRecordings`, `desktop-upload-queue.v2`, `ProtectedCustodyMigrationPair`, `CustodyMigrationValue` в `ContractFixtures`/`DesktopUploadQueueV2Tests`/`ProtectedCustodyFilesTests`) сохранены без ослабления переносимых тестов.
  - В [parity-matrix.md](../specs/200-windows-desktop-app/parity-matrix.md) добавлен актуальный срез `2026-12-20` по паритету Windows <-> macOS.

---

## 7. Финальная проверка и приемка

1. На одном закоммиченном SHA после всех этапов пройти проверки Web (`build_cabinet_js.py --check`, `ruff`, `run_local_postgres_tests.sh --focused ...` + Playwright), macOS (`swift test --package-path apps/macos` + сборка `/Applications/GRAF Dev.app`), Windows (переносимые `pytest` + `ctest` + PR на `origin/master` с проверкой `macos-pr` и `windows-pr`).
2. Прогнать свежего независимого read-only агента-ревьюера по `git diff`, этому плану, [product-gates.md](agent-guidance/product-gates.md) и [parity-matrix.md](../specs/200-windows-desktop-app/parity-matrix.md), закрыть все P1/P2 замечания.
3. Вынести в блок «Ждет владельца» проверку на живом Windows x64 хосте (WinUI 3 / WebView2 / WASAPI / MSIX / `IFileSaveDialog`), спорные решения копирайта, слияние PR и выкладку в продакшен.

---

## 8. Ждет владельца (вне критериев завершения ветки)

- Живая приемка Windows x64 MSIX (`WinUI 3` XAML, `WASAPI`, `WebView2` runtime, COM `IFileSaveDialog` и `titleBar_`/`WorkspaceZoom`).
- Решения по копирайту (`GRAF`, `«Спрашивать»`, `«Выйти»` / `«Закрыть GRAF»`) приняты владельцем 2026-12-20 и реализованы; слияние PR, локальное обновление `dev-harness` и выкладка авторизованы владельцем и выполняются после финальной проверки.
