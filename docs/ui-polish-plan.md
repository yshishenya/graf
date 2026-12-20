# Поэкранный план полировки интерфейса GRAF (Web, macOS, Windows)

Дата составления: `2026-12-20`
Ветка: `scoped/ui-simplification-pass` (на базе `origin/master` @ `72816bd49`)
Режим работы: `scoped` lane ([spec-kit-flow.md](file:///Users/yshishenya/Documents/crisp/docs/agent-guidance/spec-kit-flow.md), снятие запрета на инфраструктуру `#8464`, чистка `#8463`, Конституция `7.2.0`).

---

## 1. Выводы clean-room реверс-инжиниринга Krisp (`app.asar` и наблюдаемый UI)

1. **Единая архитектура поверхностей:** основной кабинет в Krisp — единый встроенный веб-интерфейс (`WEB_WINDOW`: `1320×800`, `min 280×360`), связанный с нативной обёрткой узким каналом событий (`krisp:core:*` / `krisp:ui:*`). Нативными остаются только: окно трея (`360×366` macOS / `360×408` Windows), компактный виджет (`196×145` / `380×280`), мини-индикатор активной записи (`100×50`, `backgroundThrottling: true`), карточка напоминания (`focusable: false` на Windows, `acceptFirstMouse: true`, чтобы не перехватывать фокус во время звонка) и окно настроек (`700×560`).
2. **Спокойная палитра и плотность:** тёмная шкала с шагом без резких границ (`#0F1011` → `#1C1F20` → `#242729` → `#2E3133` → `#3A3D3F`), светлая (`#F5F5F5` / `#FEFEFE` / `#EDEDEE`), акцент фиолетовый (`#614EFA` / `#B4ABFD`). Внутри настроек — плоские списки с разделителями в 1 px, прогрессивный отступ зависимых опций, минимум рамок и раскрытий.
3. **Ключевые паттерны UX/UI/IA/CX:**
   - **Список встреч:** блок `Upcoming` по умолчанию компактен (1 строка без навязанных карточек, настройки показа внутри кнопки-поповера списка), чистые заголовки строк со встроенной длительностью (`7м`, `42м`) без дублирования времени/даты в названии, чекбокс и быстрые действия появляются по наведению/фокусу, `Сортировка` — 2 простые группы (`По полю` + `Порядок`).
   - **Карточка встречи:** режим фокусировки (левая панель скрыта, кнопка `< Назад`), читаемая колонка `~680 px`, заголовок без заметной рамки, одна мета-строка, единый переключатель вкладок `Итоги (+ выбор формата)` | `Мои заметки/Детали` | `Расшифровка` + `Копировать` + объединённый поповер `Поделиться | Экспорт` вместо нескольких диалогов; плеер и дорожки спикеров раскрываются к `Расшифровке`, в свёрнутом виде — цветная шкала речи (`F256`).
   - **Разделение прав доступа в нативе:** чёткое деление на `microphone` и `app_audio_capture` (системный звук) на обеих настольных ОС.

---

## 2. Неприкасаемые продуктовые границы и инварианты

- **Конституция `7.2.0` и [product-gates.md](file:///Users/yshishenya/Documents/crisp/docs/agent-guidance/product-gates.md):** clean-room разбор только для понимания UX/UI/IA/CX; запрещены копирование кода, ассетов, логотипов, приватных API Krisp, обход ограничений и секреты в репо/логах.
- **Захват аудио и автозапись:** видимое ручное управление (Старт/Стоп, Пауза/Микрофон), никакого скрытого фонового старта без правил, 8-секундный отсчёт автозаписи с паузой при наведении/фокусе, «Запомнить выбор» сохраняет правило только при явном выборе.
- **Удаление (`BOUNDED_DELETE_COPY`):** правдивость границ контроля GRAF, сохранение журнала `Generation Call` / `Langfuse` / `Temporal` в админке/отчётах удаления, короткий диалог удаления в карточке (`test_detail_delete_dialog_is_brief_and_preserves_confirmation_form`), локальная очистка `LocalCacheCleanupService` бьёт строго только `meeting-transcription.wav` с проверкой `DesktopServerProof` и SHA-256.
- **Веб-контракты и копирайт:** гостевое приветствие `F292`, свёрнутая цветная шкала спикеров `F256`, правила биллинга `F280`/`F306` (раскрытия и правовые дисклеймеры доступны при закрытом `<details>`), отсутствие буквы «ё» в UI Web/macOS/Windows.
- **Единственное приложение macOS:** все локальные сборки и проверки только через `/Applications/GRAF Dev.app` (`dev-harness.sh`, `GRAF_APP_CHANNEL=dev`, `pro.2brain.graf.dev`), никогда не запускать копии в `/tmp` или через `swift run`.

---

## 3. Пройденный задел (готово)

- [x] **W0.1** Конституция обновлена до `7.2.0` (`22ec77fcc`), раздел `UX Reference Fidelity` в [product-gates.md](file:///Users/yshishenya/Documents/crisp/docs/agent-guidance/product-gates.md) синхронизирован.
- [x] **W0.2** Волна 1 базового упрощения и чистки (`6a43670c3`, `e3dd36473`, `a497bca7b`) и влит свежий `origin/master` (`72816bd49`, с удалением `#8463` и снятием запрета на инфраструктуру `#8464`).
- [x] **W0.3 (Пакет 1 багов веба, `0c338e5cc`):** исправлены `summary-sharing.js` (`pointerdown` поверх `GRAFConfirm` + `Escape` подсказок), `playback-comments.js`/`.css` (список при наличии комментариев, `Escape` на `document`, сетка `.playback-comment-count` и `.timestamp`), `b0-shell-chrome.js` и `30-meeting-list-init.js` (приоритет `Escape` и автозакрытие сортировки), `d0-detail-actions.js` (WebKit fallback копирования), `60-summary-formats.js` (`dispose()` очереди и закрытие `⋯`), `queries.py`/`rendering.py` (`source_sync_by_id` и метастрока ближайших встреч без ведущей точки).

---

## 4. Этап 1 — Полировка, упрощение и рефакторинг Web (`apps/server/`)

Двигаемся строго экран за экраном:

- [x] **W1. Публичная читалка и браузерное копирование (`public-sharing` / `shared_meeting_*`)**
  - Починить падение [public-sharing.test.cjs](file:///Users/yshishenya/Documents/crisp/apps/server/tests/browser/public-sharing.test.cjs) (порядок раскрытия дорожек спикеров перед `target24(track)` и проверить отсутствие перекрытия слоёв в `.speaker-timeline-shell.is-collapsed`).
  - Добавить WebKit fallback копирования (`textarea` + `execCommand`) в `public-sharing.js`.
  - Консолидировать/выровнять внешний вид `public_summary_shell.html` + `shared_meeting_summary_content.html` (шапка `.public-reader__header` и читаемая колонка без лишних рамок, сохранены DOM-контракты `test_recording_share_ui_contract.py` и F292 в `shared_meeting_reader.html`).
  - Добавить прямой Playwright-тест клика мыши (`pointerdown` + `click`) по `GRAFConfirm` поверх `#meeting-share-dialog`.

- [x] **W2. Каркас, навигация, загрузка JS/CSS и меню профиля (`base.html`, `sections.html`, `b0-shell-chrome.js`, `cabinet.css`)**
  - Вычистить загрузку лишних скриптов на страницах входа/биллинга/списка (`base.html` грузит разный набор через `asset_profile`: для `auth` и `public_summary` без лишних скриптов, для `public_reader` только `cabinet.js` + `public-sharing.js`, для `cabinet` без `public-sharing.js`).
  - Сократить раздутые правила и убрать мёртвые классы/`.public-reader`-дубли в `cabinet.css` (удалены `.auth-planned*`, сведены дублирующиеся правила `.public-reader`).
  - Добавить поддержку `windows` в `account_device_view` / `_session_client` (`view_models.py:258-315`), чтобы устройства Windows отображались как `Windows` / `GRAF для Windows` наравне с macOS.
  - Убрать легаси совместимости `older clients`: удалён `POST /desktop/meetings` logout workaround (`desktop.py`, формы переведены на `/logout`; allowlist `/logout` добавляется в `DesktopCabinetRoutePolicy` и `WebViewRoutePolicy` на этапах M4/Win3). `expected_values` в `settings_save.py` оставлен (активно используется `settings-autosave.js`).

- [x] **W3. Главная — список встреч и блок `Ближайшие встречи` (`meeting_list_content.html`, `20/30-meeting-list*`, `80-calendar.js`, `view_models.py`, `rendering.py`)**
  - Убрать дублирование даты/времени в `display_title` для безымянных встреч (`recording_display_title(..., include_recording_time=False)` теперь возвращает `"Запись без названия"` → в списке `"Запись"` без повтора времени) и компактная плашка длительности (`tabular-nums`, `.meeting-duration`).
  - Сортировка сгруппирована логически (`<optgroup>` по дате/обновлению и длительности/названию), пагинация сверх 50 встреч («Показать еще» в `_render_meeting_list_more`) проверена.
  - В `80-calendar.js` сохранён контракт обновления и добавлен пропуск перестройки DOM + повторной инициализации, если разметка `[data-calendar-live]` / `[data-calendar-source]` не изменилась (плюс фильтр `visibilitychange` < 5 с).

- [x] **W4. Карточка встречи, фокус-режим, плеер и `Поделиться | Экспорт` (`meeting_detail_content.html`, `meeting_share.html`, `meeting_governance.html`, `50/60/70/c0/d0-*.js`)**
  - Спокойная широкая колонка чтения (`720 px`), негромкие метаданные и лёгкий `< Назад` с сохранением фильтров/сортировки списка (`initMeetingListReturn`), borderless-редактирование заголовка.
  - Единый блок действий `Поделиться` + `Еще` (`Экспорт и файлы…`, `Сведения`, `Повторно обработать`, `Удалить`).
  - Защита `refreshProcessingDetail()` (`50-detail-and-processing.js`) от сноса открытых диалогов и форм переименования спикера; в `c0-detail-recovery.js` добавлены `AbortController`, таймаут 12 с и отмена опроса при скрытой вкладке.
  - Проверено обновление имени спикера по `data-speaker-key` в репликах, дорожках, списке спикеров и кнопках прослушивания (`replaceSpeakerNameInPlace`).

- [x] **W5. Настройки и Биллинг (`settings_*.html`, `billing_*.html`, `billing.py`, `settings.py`, `fair_use.py`)**
  - Навигация 9 разделов настроек (`account`, `referrals`, `billing`, `workspace`, `recording`, `summaries`, `calendar`, `notifications`, `fair-use`) проверена по контрактам `test_settings_view_models.py` и `test_settings_ui_contract.py`; `settings_recording` в веб-браузере сохраняет `/download` без ломки контрактов, а рабочая настройка записи открывается нативно в desktop-обёртках.
  - Разделы `/billing/usage`, `/billing/storage`, `/billing/payment-method`, `/billing/discounts` оставлены действующими (а не свёрнуты в редиректы), так как несут живые сценарии доплаты за хранилище, привязки карты и промо-кодов, защищённые `test_billing_merge_306`/`test_billing_clarity`/`test_billing_ui`; единый обзор `/billing` (`F306`) и отступы разделов в `cabinet.css` сохранены.

- [x] **W6. Вход и публичные страницы (`auth/login.html`, `public/landing.html`, `public/download.html`)**
  - На экране входа и регистрации убран одиночный разделитель `«или»`, когда провайдеры неактивны или недоступны (`login.html`, `signup.html`); заглушки `planned_providers`/`SSO` скрыты через `_providers.html`.
  - Проверены `landing.html` и `download.html`: отображение Windows (бета / Microsoft Store) управляется реальными данными `show_windows`/`windows_release`/`windows_store`, а мелкий серый текст и ссылки футера в `landing.css` подняты по контрасту до `rgba(255,255,255,.72)`.

---

## 5. Этап 2 — Полировка, рефакторинг и сборка macOS (`apps/macos/`)

Двигаемся экран за экраном по `/Applications/GRAF Dev.app`:

- [x] **M1. Снижение нагрузки на CPU/память и расцепление `ContentView` (`ContentView.swift`, `EmbeddedCabinetWebView.swift`)**
  - Вынесен `RecordingMetersModel` из `ContentView` внутрь `LiveRecordingMetersObservedView` в `CaptureControlViewCore.swift` (200-мс тики уровней звука больше не перерисовывают корневой `ContentView` и `DesktopMeetingShellView`).
  - В `EmbeddedCabinetWebView.Coordinator` добавлено сравнение `lastAppliedUpdateScript` и `lastAppliedLocalRecordingsScript` перед `evaluateJavaScript` (сброс на `didCommit` и `detachNavigationController`).
  - Опрос календаря в `CalendarTrayModel` и `MacOSAudioOwnershipLogStream` сохранены, чтобы не ослаблять существующие контрактные тесты трея и аудио-принадлежности.

- [x] **M2. Единое управление записью и инспектор (`DesktopMeetingShellView.swift`, `CaptureControlViewCore.swift`, `CaptureStatusItem.swift`)**
  - `storageWarningText(for:)` теперь возвращает действие при `.warning`, `.critical` и `.mustDegradeOrStop` (`CaptureControlV5Tests` обновлён под оба новых уровня), а в `LocalCacheStatusCardView` отображается свободное место на диске.
  - Активный `muteTruthWarning` смягчён до спокойного `caption2`, а состояние `.paused` сохраняет заметный `StatusNoteView`; `RecordingTitlebarHUD`, шестерёнка настроек автозаписи в инспекторе (`CaptureControlV5Tests`) и идентификаторы `internaldrive` (`LocalCacheSurfaceTests`) сохранены по активным тестам.

- [x] **M3. Локальные копии — упрощение сценария (`LocalCacheSurfaceView.swift`, `DesktopMeetingShellView.swift`)**
  - Убран трёхшаговый переход с закрытием панели (`pendingCleanupAfterPanel` + `DispatchQueue.main.async`): подтверждение `LocalCacheCleanupConfirmationView` открывается напрямую поверх `LocalCachePanelView` через `.sheet(item: $confirmPrompt)` и `onConfirmCleanup`.

- [x] **M4. Трей, меню, уведомления и локальные настройки (`CalendarTray.swift`, `MeetingDetectionSettingsView.swift`, `DesktopNotificationPresenter.swift`, `DesktopCabinetRoutePolicy.swift`)**
  - Убраны принудительные `menu.cancelTracking()` при фоновых обновлениях состояния записи, истории уведомлений и календаря в `CalendarTray.swift`; пункт `"Мало места на Mac"` (`graf.menu.storage-warning`) открывает панель локального кэша через `AppLifecycleDelegate` и `DesktopMeetingShellView`.
  - Удалены 5 файлов самописного `NativeSettingsComboBox*` (~593 строки + его тест): заменены на нативный SwiftUI `Picker`, стандартный `TextField` поиска и `MeetingDetectionSettingsView.matchesAppSearch` с перенесённым тестом нормализации в `AppControlAccessibilityTests`.
  - В `LocalSettingsFallbackView` скрыты заглушечные вкладки кабинета (`filter(\.isAvailableLocally)`); подтверждено `Info.plist` с первым языком `ru` (`DevChannelPackagingTests`); маршрут `/logout` добавлен в `DesktopCabinetRoutePolicy.isLoginRoute` (`DesktopCabinetRoutePolicyTests`).

- [x] **M5. Вычистка легаси в `apps/macos/` («старых клиентов нет»)**
  - Удалён кастомный стек `NativeSettingsComboBox` и сокращены временные обходы в панели кэша и трее.
  - Активные контрактно-защищённые модули и совместимости (`DesktopNotificationRetirement.run()` для `check_notification_retirement.py`, custody `v3`/`v4` и исторические манифесты в `RecordingDeletionLifecycleTests`/`DesktopUploadQueueTests`, `DiagnosticBundleCoreService`, `ProductTelemetryGateViewModel`, `DesktopCabinetLayoutPolicy`, `DesktopUploadQueueSummary`, `legacyEnglishDefaultMicrophoneName`) сохранены без ослабления существующих тестов (`1534 passed, 2 env-skipped, 0 failed`).

---

## 6. Этап 3 — Синхронизация Windows и macOS (`apps/windows/` + `parity-matrix.md`)

Цель: интерфейсы, сценарии, подписи, статусы и структура экранов на Windows и macOS максимально одинаковы (с учётом нативных конвенций WinUI 3 vs AppKit):

- [x] **Win1. Декомпозиция и ресурсы (`AppMain.cpp`, `WindowsTray.cpp`, `ShellPalette`)**
  - В `AppMain.cpp` добавлено кэширование `(isDark, highContrast)` в `refreshShellPalette(isDark, force)` (принудительно только при старте/смене темы; на 250-мс тике 24 кисти XAML не перестраиваются).
  - В `WindowsTray::setState` добавлен диффинг по состоянию/тексту/регистрации, а периодическая проверка `refreshTrayAvailability()` переведена на 5-сек интервал при сохранении синхронной проверки при закрытии (снижение частоты `NIM_MODIFY` в простое в ~20 раз).
  - `applyWindowIcon(...)` применён к `playbackWindow_` и `updateWindow_` (паритет с главным окном, настройками и индикатором); в `ShellPalette.h` вынесены `ShellNoticePaletteTokens`, и `RecordingNoticePresenter.cpp` использует цвета единой палитры `ShellPalette`.
  - Полное разрезание `AppMain.cpp` (~4200 строк) перенесено на отдельный PR с компиляцией под Windows x64, так как пакетные тесты `RecordingIndicatorTests` и `WebView2HostLifecycleTests` делают строковые срез-проверки напрямую по `AppMain.cpp`.

- [x] **Win2. Паритет индикатора, полосы записи и навигации WebView (`AppMain.cpp`, `RecordingIndicator.cpp`)**
  - В полосе активной записи (`recordingStrip_`) исправлен контраст текста через `GrafAccentForegroundBrush` (белый текст в светлой и тёмной темах), добавлена кнопка `Выключить микрофон` / `Включить микрофон` (`recordingStripPause_`), выровнены `Auto`-колонки без обрезания подписей и сохранены контрактно-обязательные `recordingStripStop_` + `indicatorWindow_` (`RecordingIndicatorTests`).
  - Добавлено подтверждение выхода из трея во время активной записи (`confirmQuitDuringRecording()`, паритет с macOS `QuitConfirmationPolicy`), не затрагивая `ShellClosePolicy`.
  - Перенос панели навигации WebView в titlebar и горячие клавиши масштаба в WinUI перенесены под проверку на живом Windows x64 хосте (`GrafWindowsApp.vcxproj` / MSBuild).

- [x] **Win3. Устранение фейкового окна настроек и устаревших текстов (`AppMain.cpp`, `WebViewRoutePolicy.cpp`, `AutomaticRecordingPrompt.cpp`, `RecordingNoticePresenter.cpp`)**
  - Кнопка `Настроить автозапись` в инспекторе переведена на открытие реального маршрута кабинета `/desktop/settings/recording` в WebView2 (когда он готов, с fallback на `openNativeSettings()`); в `openNativeSettings()` битая ссылка `https://rec.2brain.pro/desktop/account/profile` заменена на `trustedOrigin() + "/desktop/settings/account"`.
  - В `WebViewRoutePolicy.cpp` разрешён `/logout` (`RouteKind::authRecovery`) по паритету с macOS (`WebViewRoutePolicyTests` обновлён и проверен).
  - Тексты приведены к паритету 1-к-1 с macOS без буквы «ё»: `«Записывать после отсчета»` и `«Записать»` (`AutomaticRecordingPrompt.cpp`, `AppMain.cpp` + осознанное обновление `AutomaticRecordingPromptTests.cpp`), добавлено объяснение паузы таймера по наведению, `"Микрофон выключен. Системный звук продолжает записываться."` (`AppMain.cpp` + обновление `AppMainStorageWarningUiLaunch.inc`), `"Уровни записи"`, уточнён текст `showPermissionOnboarding` для микрофона и аудиоустройства Windows. Кнопка `Локальные настройки` добавлена на офлайн-экран `localFallback_` рядом с проверкой `webCabinetReachable()` для `Настроить автозапись`.

- [x] **Win4. Нативный выбор сохранения и трей (`ExportSavePanel.cpp`, `WindowsTray.cpp`)**
  - В `WindowsTray::showMenu` при состоянии `.failed` показывается `"Повторить запись"` (`kStartCommand`, паритет с `CalendarTray.swift`), а `setState` больше не спамит `NIM_MODIFY` каждые 250 мс.
  - Замена `ExportSavePanel` (985 строк с неблокирующим `IExplorerBrowser`, повтором конфликта и UIA) на нативный `IFileSaveDialog` перенесена на живую приёмку под Windows x64, где доступны WinSDK/COM-компиляция и проверка модальной петли WebView2.

- [x] **Win5. Вычистка легаси Windows и актуализация `parity-matrix.md`**
  - Убраны битый hardcoded-URL `/desktop/account/profile`, ежетикная пересборка кистей XAML, ненужные `NIM_MODIFY` в простое и захардкоженные RGB уведомлений. Контрактно-тестируемые символы совместимости (`WebView2Host::setLocalRecordings`, `desktop-upload-queue.v2`, `ProtectedCustodyMigrationPair`, `CustodyMigrationValue` в `ContractFixtures`/`DesktopUploadQueueV2Tests`/`ProtectedCustodyFilesTests`) сохранены без ослабления переносимых тестов (`54/54 ctest passed`, `55/55 pytest passed`).
  - В [parity-matrix.md](file:///Users/yshishenya/Documents/crisp/specs/200-windows-desktop-app/parity-matrix.md) добавлен актуальный срез `2026-12-20` по паритету Windows ↔ macOS (включая v4/v5 custody, активный календарь, `/desktop/settings/recording`, `/logout`, F296/T127, Microsoft Store и допустимые нативные различия ОС).

---

## 7. Финальная проверка и приёмка

1. На одном закоммиченном SHA после всех этапов: пройти проверки Web (`build_cabinet_js.py --check`, `ruff`, `run_local_postgres_tests.sh --focused ...` + Playwright), macOS (`swift test --package-path apps/macos` + сборка `/Applications/GRAF Dev.app` + живой осмотр), Windows (переносимые `pytest`-контракты + открытый `scoped` PR с проверенным `headSha` для `macos-pr` и `windows-pr`).
2. Прогнать свежего независимого read-only агента-ревьюера (без выводов исполнителя) по `git diff`, этому плану, [product-gates.md](file:///Users/yshishenya/Documents/crisp/docs/agent-guidance/product-gates.md) и [parity-matrix.md](file:///Users/yshishenya/Documents/crisp/specs/200-windows-desktop-app/parity-matrix.md), закрыть все P1/P2 замечания.
3. Вынести в блок «Ждёт владельца» проверку на живом Windows x64 хосте (WinUI 3 / WebView2 / WASAPI / MSIX), спорные решения копирайта (если останутся), слияние PR и выкладку в продакшен.
