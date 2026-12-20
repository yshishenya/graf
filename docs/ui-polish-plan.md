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

- [ ] **W4. Карточка встречи, фокус-режим, плеер и `Поделиться | Экспорт` (`meeting_detail_content.html`, `meeting_share.html`, `meeting_governance.html`, `50/60/70/c0/d0-*.js`)**
  - Ввести чистый режим фокусировки (широкая читаемая колонка, borderless-редактирование заголовка вместо заметного `<input>` с рамкой, 1 строка метаданных, кнопка назад с сохранением фильтров/сортировки списка).
  - Объединить разбросанные действия шаринга, копирования и скачивания в спокойный блок (сохраняя контракты `test_detail_shell_*`, `summary-sharing`, `confirm-dialog`).
  - Убрать деструктивное `detail.replaceWith(nextDetail)` (`50-detail-and-processing.js:826`) и 3-секундный опрос без `AbortController`/таймаута (`c0-detail-recovery.js`); объединить фоновые опросы, обновляя только изменившиеся узлы без сноса открытых форм и диалогов.
  - Проверить область переименования спикера (обновляется в сегментах/дорожках и участниках/итогах где привязан `speaker_key`).

- [ ] **W5. Настройки и Биллинг (`settings_*.html`, `billing_*.html`, `billing.py`, `settings.py`, `fair_use.py`)**
  - Упростить навигацию настроек (убрать мёртвые/заглушечные разделы: напр. браузерную заглушку `settings_recording_content.html` или свести 9 пунктов в ясную структуру; `fair-use` показывать только при наличии активных проверок или перенести ссылкой в Аккаунт, сохранив URL для прямых переходов).
  - Зачистить лишние раздельные страницы биллинга (`F306`): перевести `/billing/usage`, `/billing/storage`, `/billing/payment-method`, `/billing/discounts` в 307-редиректы на единый `/billing` (с проверкой контрактов `test_billing_clarity.py` / `test_billing_accessibility.py` — обновляя/перенося проверки на канонический `/billing` без ослабления инвариантов F280/F306), упростить `billing_overview_content.html` (перенести условную логику во view-model).

- [ ] **W6. Вход и публичные страницы (`auth/login.html`, `public/landing.html`, `public/download.html`)**
  - Почистить экран входа: не показывать неработающие заглушки «скоро» / мёртвый `SSO` на видном месте (убрав визуальный шум без поломки `active_providers` и контрактов auth).
  - Проверить лендинг (`landing.html`) и страницу скачивания (`download.html`) на единый бренд (`ГРАФ`/`GRAF`), отсутствие устаревших заглушек «Windows скоро» (уже актуально для Windows+macOS!), читаемый контраст мелкого текста и ясную подачу условий тарифа/пробного периода и разрешений ОС.

---

## 5. Этап 2 — Полировка, рефакторинг и сборка macOS (`apps/macos/`)

Двигаемся экран за экраном по `/Applications/GRAF Dev.app`:

- [ ] **M1. Снижение нагрузки на CPU/память и расцепление `ContentView` (`ContentView.swift`, `EmbeddedCabinetWebView.swift`)**
  - Вынести `@State private var liveRecordingLevels` из корневого `ContentView` в локальную наблюдаемую модель внутри `LiveRecordingMetersView` (чтобы 200-мс тик не перерисовывал `ContentView.body`, `DesktopMeetingShellView` и не гонял `applyUpdateVisibility`/`applyLocalRecordingRows` в `WKWebView` 5 раз в секунду!).
  - Добавить диффинг (сравнение с последним переданным снимком) перед `evaluateJavaScript` в `EmbeddedCabinetWebView.Coordinator`.
  - Убрать дублирующий 30-секундный опрос календаря (объединить источник данных календаря между `ContentView` и `CalendarTrayController`, не запускать лишний сетевой поллинг при закрытом окне/трее где не нужно).
  - Убрать фоновый спавн/мертвую логику `MacOSAudioOwnershipLogStream` (где в проде не используется) и неиспользуемые два 1-сек `TimelineView` одновременно.

- [ ] **M2. Единое управление записью и инспектор (`DesktopMeetingShellView.swift`, `CaptureControlViewCore.swift`, `CaptureStatusItem.swift`)**
  - Убрать дубли статусов и кнопок активной записи (оставить одну спокойную пилюлю в заголовке `RecordingTitlebarHUD` + согласованный компактный блок в инспекторе без повторного комплекта одинаковых контролов).
  - Убрать вторую шестерёнку в инспекторе и разнобой `internaldrive` (одна настройка в шапке или явная текстовая ссылка).
  - Убрать шумное постоянное предупреждение `muteTruthWarningText` при нормальной записи и устаревающее после выгрузки `localRecordingStatus`.
  - Починить предупреждение нехватки места: показывать понятное предупреждение и действие освобождения места не только для `.warning`, но и для `.critical` и `.mustDegradeOrStop` (обновив `CaptureControlV5Tests` осознанно, без ослабления защит), плюс показывать свободное место на диске в карточке `LocalCacheStatusCardView`.

- [ ] **M3. Локальные копии — упрощение сценария (`LocalCacheSurfaceView.swift`, `DesktopMeetingShellView.swift`, `ContentView.swift`)**
  - Упростить 3-шаговую цепочку «панель → закрытие по async → вторая шторка подтверждения» до одного ясного списка/подтверждения с названиями встреч и единого поведения как из кнопки инспектора, так и из веб-списка (вместо `LocalCacheCleanupConfirmationView` + разрозненного `NSAlert`).

- [ ] **M4. Трей, меню, уведомления и локальные настройки (`CalendarTray.swift`, `MeetingDetectionSettingsView.swift`, `DesktopNotificationPresenter.swift`, `NativeSettingsComboBox*.swift`)**
  - Убрать принудительный `menu.cancelTracking()` при открытом меню трея (`CalendarTray.swift`), обновить пункты: кликабельная «Мало места на Mac», понятные действия для встреч без ссылки и честное подменю уведомлений без псевдо-активных пустышек.
  - Заменить ~593 строки самописного `NativeSettingsComboBox*` на нативный SwiftUI `Picker` + стандартное поле поиска; скрыть в `LocalSettingsFallbackView` заглушечные вкладки веб-кабинета, если кабинет недоступен.
  - Починить единую локализацию (`ru` первым языком в `Info.plist`/сборке dev) и добавить `logout` в `DesktopCabinetRoutePolicy` взамен совместимости `POST /desktop/meetings`.

- [ ] **M5. Вычистка легаси в `apps/macos/` («старых клиентов нет»)**
  - Удалить/вычистить неподключённые в проде модули и старую совместимость: поддержку манифестов `v3`/`v4` (`legacySchemaVersion`, `historicCompatibilitySchemaVersions`, старые `mic.wav`/`incoming.wav`, `.historicalPackage`, `"2brain_virtual"`, `legacyEnglishDefaultMicrophoneName`), миграцию `UserDefaults` ключей старых уведомлений (`DesktopNotificationPreferences`), мёртвые типы `DiagnosticBundleCoreService`/`DiagnosticRedactor` (если не требуются контрактами сборки `ContractValidation`), `ProductTelemetryGateViewModel`, `DesktopCabinetLayoutPolicy`, `DesktopUploadQueueSummary`, `CaptureRecoveryService.recover(...)` и `PlatformSupport`/`SystemAudioCPUGateEvaluator` (после сверки всех контрактов и пересборки `TwoBrainRecSharedTests` + `/Applications/GRAF Dev.app`).

---

## 6. Этап 3 — Синхронизация Windows и macOS (`apps/windows/` + `parity-matrix.md`)

Цель: интерфейсы, сценарии, подписи, статусы и структура экранов на Windows и macOS максимально одинаковы (с учётом нативных конвенций WinUI 3 vs AppKit):

- [ ] **Win1. Декомпозиция и ресурсы (`AppMain.cpp`, `WindowsTray.cpp`, `ShellPalette`)**
  - Вынести XAML/UI-блоки из 4117-строчного `AppMain.cpp` в читаемые модули (панель записи, инспектор, окно локального плеера/обновлений) и вынести UI-строки из `NativeCapture.h`.
  - Убрать безусловную пересборку 24 кистей в `Application::Current().Resources()` и вызовы `Shell_NotifyIconW(NIM_MODIFY)` каждые 250 мс в простое (обновлять только при реальном изменении состояния/темы).
  - Применить `applyWindowIcon(...)` и единую палитру `ShellPalette` ко всем окнам (`playbackWindow_`, `updateWindow_`, `RecordingNoticePresenter` вместо захардкоженных RGB).

- [ ] **Win2. Паритет индикатора, полосы записи и навигации WebView (`AppMain.cpp`, `RecordingIndicator.cpp`)**
  - Убрать дублирующую ярко-фиолетовую `recordingStrip_` (`#342087`) и тяжёлое отдельное `CompactOverlay` `indicatorWindow_` там, где достаточно встроенной компактной пилюли в заголовке по единому образцу `RecordingTitlebarHUD` macOS (с кнопками `Выключить микрофон` + `Остановить`, таймером и подсказкой `ShortRecordingHint` про 30 секунд), сохранив видимый системный индикатор при свёрнутом главном окне как требует UX/T081-T082.
  - Перенести навигацию WebView (`Домой / Назад / Вперед / Обновить`) ближе к заголовку окна (по образцу macOS, убрав лишнюю 48-px полосу).
  - Добавить `WorkspaceZoom` (горячие клавиши масштаба), подтверждение закрытия окна/выхода во время активной записи (паритет `QuitConfirmationPolicy`), меню/ссылки `Справка` и баннер обновлений.

- [ ] **Win3. Устранение фейкового окна настроек и устаревших текстов (`AppMain.cpp`, `WebViewRoutePolicy.cpp`, `AutomaticRecordingPrompt.cpp`, `RecordingNoticePresenter.cpp`)**
  - Открывать `/desktop/settings/account` и `/desktop/settings/recording` прямо в WebView2 (как на macOS — мосты `grafRecordingSettings` и `grafNotificationSettings` в `NativeSettingsBridge` уже готовы!), убрав однопунктовое фейковое `settingsWindow_` с захардкоженной ссылкой `https://rec.2brain.pro/...`, оставив компактный офлайн-fallback по паритету с macOS.
  - Синхронизировать все тексты 1-к-1 с macOS: `"Микрофон на паузе..."` → `"Микрофон выключен. Системный звук продолжает записываться..."`; `"Спрашивать"` / `"Записать сейчас"` → `"Записывать после отсчета"` / `"Записать"`; добавить в карточку 8-секундного отсчёта текст про остановку таймера при наведении; выровнять подписи инспектора (`"Уровни записи"`, `"По умолчанию Windows"` и др.), проследить отсутствие буквы «ё» (`test_windows_ui_text_contract.py`).
  - Привести онбординг разрешений (`showPermissionOnboarding`) к ясному пошаговому экрану (микрофон + системный звук WASAPI + восстановление) по паритету с macOS `DesktopPermissionOnboardingView`.
  - Подключить в UI календарную подсказку в инспекторе (`MeetingReminderModel::recordCandidates` — T104) и команду очистки локальных копий (`LocalCacheCleanupPair` — F296).

- [ ] **Win4. Нативный выбор сохранения и трей (`ExportSavePanel.cpp`, `WindowsTray.cpp`)**
  - Заменить серую Win32 `COLOR_BTNFACE` панель `ExportSavePanel` на современный системный `IFileSaveDialog` (COM File Save Dialog Windows 10/11 в теме ОС, паритет с `NSSavePanel` macOS).
  - В `WindowsTray`: добавить состояния иконок (запись, микрофон выключен, ошибка), живой таймер/статус, пункт `"Повторить запись"` при `.failed`, выровнять поведение скрытых/пустых уведомлений и обновлений (показывать пункт обновления при доступном релизе или проверке по единому правилу с macOS).

- [ ] **Win5. Вычистка легаси Windows и актуализация `parity-matrix.md`**
  - Удалить мёртвые пути в `apps/windows/`: `WebView2Host::setLocalRecordings` / `localRecordings_` / `!protectedLocalMode_`, остатки незащищённой `queue_` и `DesktopUploadRecoveryScheduler`, недовычищенные структуры `ProtectedCustodyMigrationPair` / `CustodyMigrationValue` / `legacy.originals` / `storeBirth`, переименовать или вычистить устаревшее `desktop-upload-queue.v2` → `v4`, убрать неиспользуемый `settingsWindow_` код.
  - Полностью актуализировать [parity-matrix.md](file:///Users/yshishenya/Documents/crisp/specs/200-windows-desktop-app/parity-matrix.md) (убрать опровергнутые утверждения про `v2/v3`, «календарь исключён», «нет серверного `/desktop/settings/recording`», обновить разделы индикатора, Store, F296, T127 и допустимые нативные отличия ОС).

---

## 7. Финальная проверка и приёмка

1. На одном закоммиченном SHA после всех этапов: пройти проверки Web (`build_cabinet_js.py --check`, `ruff`, `run_local_postgres_tests.sh --focused ...` + Playwright), macOS (`swift test --package-path apps/macos` + сборка `/Applications/GRAF Dev.app` + живой осмотр), Windows (переносимые `pytest`-контракты + открытый `scoped` PR с проверенным `headSha` для `macos-pr` и `windows-pr`).
2. Прогнать свежего независимого read-only агента-ревьюера (без выводов исполнителя) по `git diff`, этому плану, [product-gates.md](file:///Users/yshishenya/Documents/crisp/docs/agent-guidance/product-gates.md) и [parity-matrix.md](file:///Users/yshishenya/Documents/crisp/specs/200-windows-desktop-app/parity-matrix.md), закрыть все P1/P2 замечания.
3. Вынести в блок «Ждёт владельца» проверку на живом Windows x64 хосте (WinUI 3 / WebView2 / WASAPI / MSIX), спорные решения копирайта (если останутся), слияние PR и выкладку в продакшен.
