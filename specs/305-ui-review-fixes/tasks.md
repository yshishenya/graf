# Tasks: Исправления интерфейса по ревью 2026-12-12

Feature: 305. Lane: high-risk. Source: [spec.md](spec.md), [plan.md](plan.md). Umbrella issue: #8309.

Работа выполнена до оформления задач; статусы отражают фактический результат.
Задачи — по поверхностям интерфейса, чтобы ревью шло срезами.

## Phase 1: Админка

- [X] T001 [US1] Исправить смену роли (500) и CSRF форм «Детекции встреч» (403), добавить подтверждение опасных действий, русские сообщения, журнал «Кто / Над чем / Причина», фильтры. Файлы: `apps/server/src/twobrain_rec_server/admin/**`, тесты `tests/integration/test_admin_web_forms.py`, `tests/unit/test_admin_presentation.py`. FR-001/002. (Issue #8310)

## Phase 2: Кабинет

- [X] T002 [US2] Список встреч «Показать еще», меню профиля без заглушек, вход и регистрация без мёртвых ссылок, Escape, единицы и длительности, окно загрузки с лимитами и ошибками, пустой список, закрытие аккаунта, русские подписи состояний (тест `tests/unit/test_cabinet_ui_text.py`), страница встречи, мобильная шапка, опрос, подложка диалогов, удаление мёртвого кода. FR-003–006. (Issue #8311)
- [X] T003 [US2] Окно «Поделиться» из двух блоков, единое окно «Экспорт и файлы», страница «Аккаунт» с перенаправлениями, пункты бокового меню настроек. Файлы: `cabinet/templates/cabinet/fragments/meeting_share.html`, `cabinet/static/cabinet/summary-sharing.js`, `cabinet/rendering.py`, `cabinet/web_routes/settings.py`. FR-007/008. (Issue #8312)
- [ ] T004 [US2] Свести «Обзор оплаты» и «Подписку» — НЕ сделано сознательно (связано потоками `return_to` и платёжными тестами); оставлено владельцу как отдельная фича. FR-014. (Issue #8313)

## Phase 3: Публичные страницы

- [X] T005 [US3] Шрифты и контраст, тексты про пробный период и автопродление, «Оплата временно недоступна», скачивание без Linux. Файлы: `apps/server/src/twobrain_rec_server/public/**`. FR-009. (Issue #8314)

- [X] T020 [US3] Находка Д17: иллюстрация продукта в первом экране лендинга (рисунок в HTML/CSS/SVG, вымышленные данные, текстовое описание и подпись). Файлы: `public/templates/public/landing.html`, `public/static/public/landing.css`, тесты `tests/contract/test_public_landing_contract.py`, `tests/unit/test_public_landing.py`. FR-019. (Umbrella #8309)
- [X] T021 [US3] Находка Д20: версия и размер установщика macOS на странице скачивания из самого `graf.pkg` (`public/macos_installer.py`), честный текст про Windows. Файлы: `public/templates/public/download.html`, `public/web.py`, тесты `tests/unit/test_public_macos_installer.py`, `tests/unit/test_public_windows_feed.py`. FR-020. (Umbrella #8309)

## Phase 4: macOS

- [X] T006 [US4] Русская локализация, меню «Запись», ⌘W, переписанные тексты, состояние «сервер недоступен». FR-010. (Issue #8315)
- [X] T007 [US4] Подтверждение выхода во время записи (`QuitConfirmationPolicy`), пауза отсчёта автозаписи при наведении и фокусе. FR-011/012. (Issue #8316)

- [X] T012 [US4] Д1: единый цвет индикатора записи (красный запись и сбой, желтый ограничение и микрофон выключен, зеленый только «готово»), один источник `CaptureStatusItem.indicatorColor` для плашки, рейки и заголовка окна. Файлы: `Capture/CaptureStatusPresentation.swift`, `CaptureStatusItem.swift`, `CaptureControlViewCore.swift`, `Cabinet/DesktopMeetingShellView.swift`, тест `Shared/Tests/RecordingIndicatorColorTests.swift`. FR-021.
- [X] T013 [US4] Д4: подсказка «Запись короче 30 секунд не сохраняется» рядом с таймером и в плашке, пока запись короткая; правило хранения и остановка не менялись (порог вынесен в `LocalRecordingManifest.shortRecordingThresholdSeconds`). Файлы: `Capture/ShortRecordingHint.swift`, `Shared/Sources/Models/AudioModelCore.swift`, тест `Shared/Tests/ShortRecordingHintTests.swift`. FR-022.
- [X] T014 [US4] У1: значок и цвет состояния записи в рейке, плашке и заголовке окна берутся из одного описания `CaptureStatusPresentation`; подписи меню-бара уже брались оттуда. Тесты `RecordingIndicatorColorTests`. FR-021.
- [X] T015 [US4] У5: `NativeSettingsComboBox.swift` (579 строк) разделен на четыре файла без смены поведения: ядро, поле и обертка, части выпадающего списка, координатор. Проверка: существующие `NativeSettingsComboBoxTests`. FR-023.
- [X] T016 [US4] Н2: меню «Справка» (две существующие страницы сайта `/help`), меню значка в Dock («Начать запись», «Остановить запись», микрофон) и пометка «Запись» на значке, пока запись идет. Файлы: `AppShell/HelpLinks.swift`, `DockRecordingIndicator.swift`, `AppMenuBuilder.swift`, `AppLifecycleDelegate.swift`, тесты `AppMenuBuilderTests`. FR-024.
- [X] T017 [US4] Решение владельца про «ё»: в видимых русских строках macOS везде «е» (в том числе F305: «Идет запись. Завершить и сохранить?»). Тесты, закреплявшие старые строки, обновлены. FR-025.

## Phase 5: Windows

- [X] T008 [US5] Строки индикатора, трея и кнопки микрофона (без сборки). FR-013. (Issue #8317)
- [X] T040 [US5] Windows: правило «е вместо ё» во всех видимых строках (решение владельца 2026-12-13), понятные тексты окна обновлений вместо языка приемки (Д7), подтверждение «Назначить и отправить запись?» без сырых ID (тоже Д7), пошаговый текст окна доступа к микрофону (Д6, только текст). Файлы: `apps/windows/RecApp/**` (строки), тесты `apps/windows/Tests/GrafWindowsCoreTests/WindowsAppUpdateTests.cpp`, `RecordingOutcomeTextTests.cpp`, `apps/windows/Tests/GrafWindowsPackageTests/RecordingIndicatorTests.cpp`, `apps/server/tests/contract/test_windows_ui_text_contract.py`. Проверено переносимой сборкой CMake на macOS, на Windows не запускалось. FR-013. (Отдельного issue нет: закрывается через umbrella #8309). FR-026.
- [ ] T041 [US5] Windows: разные значки трея для состояний «идет запись», «микрофон выключен», «проблема» (Д5). Нужны ресурсы значков и проверка `Shell_NotifyIcon` на Windows; не делать без Windows-хоста.
- [ ] T042 [US5] Windows: первый запуск с проверкой микрофона и автоматической повторной проверкой при возврате в окно (Д6, логика). Нужна проверка разрешений Windows на живой системе.
- [ ] T043 [US5] Windows: защита от выключения системы во время записи (`WM_QUERYENDSESSION`, `ShutdownBlockReasonCreate`), запуск при входе в систему (`StartupTask` в манифесте и включение в настройках), кнопка микрофона в компактной панели (Н5). Нужна проверка на Windows; показ имени аккаунта и рабочего пространства вместо ID в подтверждении «Назначить и отправить» требует нового поля от сервера.

## Phase 6: Проверка и закрытие

- [X] T009 Выполнить автоматические проверки из [quickstart.md](quickstart.md), записать результаты в [validation.md](validation.md).
- [ ] T010 Живая проверка GRAF Dev: меню, ⌘Q и микрофон во время записи выполнены 2026-12-13; карточка отсчёта, 5xx и Windows не выполнены, см. validation.md. (Issue #8318)
- [ ] T011 Required GitHub-проверки на точном SHA PR (governance-fast, macos-pr, pr-metadata); убедиться по `scripts/validate-pr-checks.py`.

## Phase 7: Продолжение по кабинету (находки Д16, Н3, Н4)

Добавлено после первых слайсов, когда обнаружилось, что часть находок ревью осталась без исправления. Основание: `docs/ui-review-2026-12-12/README.md`, раздел 10.

- [X] T030 [US2] Единое окно подтверждения на `<dialog>` вместо `window.confirm` (находки Д16 и Н4): новый `apps/server/src/twobrain_rec_server/cabinet/static/cabinet/confirm-dialog.js` (роль `alertdialog`, подписи, фокус на безопасной кнопке, Escape, возврат фокуса, очередь вопросов), подключение в `cabinet/templates/cabinet/base.html`, замена вызовов в `summary-sharing.js`, `settings-autosave.js`, `js/60-summary-formats.js`, `js/90-settings.js` (пересобран `cabinet.js`), подтверждение отключения способа входа через `data-confirm`. Тесты: `tests/browser/confirm-dialog.test.cjs`, `tests/browser/sharing-owner.test.cjs` (тёмные прогоны идут через новое окно), `tests/contract/test_cabinet_confirm_dialog_contract.py`. Запасной путь на системное окно оставлен только на случай, если сам скрипт не загрузился. Issue: umbrella #8309.
- [X] T031 [US2] Поиск по тексту расшифровки на странице встречи (находка Н3, поиск без серверного маршрута): `static/cabinet/transcript-search.js`, форма в `cabinet/templates/cabinet/pages/meeting_detail_content.html`, стили в `cabinet.css`. Ищет по уже показанному тексту, разметку не меняет, подсвечивает через CSS Custom Highlight API. Тесты: `tests/browser/transcript-search.test.cjs`, `tests/unit/test_cabinet_web_shell.py`. Переименование спикера прямо в тексте НЕ сделано (отдельный срез). Issue: umbrella #8309.
- [X] T032 [US2] Подсказка по горячим клавишам плеера записи (находка Н4): кнопка и окно в `cabinet/rendering.py` (`_render_available_playback`), открытие в `js/70-meeting-detail-ui.js`, значки Lucide `keyboard`, `chevron-up`, `chevron-down` в `cabinet/templates/cabinet/components/icons.html` и `docs/third-party-notices.md`. Тест: `tests/unit/test_cabinet_web_shell.py`. Issue: umbrella #8309.
- [X] T033 [US2] Список встреч без мигания при поиске и смене фильтра (находка Д13, вторая половина): `js/20-meeting-list-core.js` (`showMeetingListLoading` оставляет прежние строки), правило в `cabinet.css` (строки тускнеют, заставка сворачивается в подпись для чтения с экрана). Редкий опрос списка (1, 3, 10 с) уже был: добавлен тест смены интервала. Тесты: `tests/browser/meeting-list-search-loading.test.cjs`, `tests/unit/test_cabinet_web_shell.py::test_meeting_list_polling_slows_down_the_longer_it_waits`. Issue: umbrella #8309.

## Dependencies

T001–T008, T012–T017, T020, T021, T040 независимы по файлам. T009 после T001–T008. T010 после T009 и разрешённого обновления стенда. T011 после push. T041–T043 ждут Windows-хост.

## GitHub owners

- T001: https://github.com/yshishenya/graf/issues/8310
- T002: https://github.com/yshishenya/graf/issues/8311
- T003: https://github.com/yshishenya/graf/issues/8312
- T004: https://github.com/yshishenya/graf/issues/8313
- T005: https://github.com/yshishenya/graf/issues/8314
- T006: https://github.com/yshishenya/graf/issues/8315
- T007: https://github.com/yshishenya/graf/issues/8316
- T008: https://github.com/yshishenya/graf/issues/8317
- T010: https://github.com/yshishenya/graf/issues/8318
- T020 и T021 отдельных issues не имеют: учитываются под umbrella #8309.
- T040 отдельного issue не имеет: закрывается через umbrella #8309. T041–T043: issue ещё не заведены (нужен Windows-хост для проверки); до этого следить по этому списку.
- Umbrella: https://github.com/yshishenya/graf/issues/8309
- T009 и T011 отдельных issues не имеют: закрываются через umbrella #8309 и PR.
- T012–T017 добавлены после основной работы; отдельные issues для них не создавались (работа идет под umbrella #8309, `Refs #8309`).
