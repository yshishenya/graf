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

## Phase 4: macOS

- [X] T006 [US4] Русская локализация, меню «Запись», ⌘W, переписанные тексты, состояние «сервер недоступен». FR-010. (Issue #8315)
- [X] T007 [US4] Подтверждение выхода во время записи (`QuitConfirmationPolicy`), пауза отсчёта автозаписи при наведении и фокусе. FR-011/012. (Issue #8316)

## Phase 5: Windows

- [X] T008 [US5] Строки индикатора, трея и кнопки микрофона (без сборки). FR-013. (Issue #8317)
- [X] T012 [US5] Windows: правило «е вместо ё» во всех видимых строках (решение владельца 2026-12-13), понятные тексты окна обновлений вместо языка приемки (Д7), подтверждение «Назначить и отправить запись?» без сырых ID (тоже Д7), пошаговый текст окна доступа к микрофону (Д6, только текст). Файлы: `apps/windows/RecApp/**` (строки), тесты `apps/windows/Tests/GrafWindowsCoreTests/WindowsAppUpdateTests.cpp`, `RecordingOutcomeTextTests.cpp`, `apps/windows/Tests/GrafWindowsPackageTests/RecordingIndicatorTests.cpp`, `apps/server/tests/contract/test_windows_ui_text_contract.py`. Проверено переносимой сборкой CMake на macOS, на Windows не запускалось. FR-013. (Отдельного issue нет: закрывается через umbrella #8309)
- [ ] T013 [US5] Windows: разные значки трея для состояний «идет запись», «микрофон выключен», «проблема» (Д5). Нужны ресурсы значков и проверка `Shell_NotifyIcon` на Windows; не делать без Windows-хоста.
- [ ] T014 [US5] Windows: первый запуск с проверкой микрофона и автоматической повторной проверкой при возврате в окно (Д6, логика). Нужна проверка разрешений Windows на живой системе.
- [ ] T015 [US5] Windows: защита от выключения системы во время записи (`WM_QUERYENDSESSION`, `ShutdownBlockReasonCreate`), запуск при входе в систему (`StartupTask` в манифесте и включение в настройках), кнопка микрофона в компактной панели (Н5). Нужна проверка на Windows; показ имени аккаунта и рабочего пространства вместо ID в подтверждении «Назначить и отправить» требует нового поля от сервера.

## Phase 6: Проверка и закрытие

- [X] T009 Выполнить автоматические проверки из [quickstart.md](quickstart.md), записать результаты в [validation.md](validation.md).
- [ ] T010 Живая проверка GRAF Dev: меню, ⌘Q и микрофон во время записи выполнены 2026-12-13; карточка отсчёта, 5xx и Windows не выполнены, см. validation.md. (Issue #8318)
- [ ] T011 Required GitHub-проверки на точном SHA PR (governance-fast, macos-pr, pr-metadata); убедиться по `scripts/validate-pr-checks.py`.

## Dependencies

T001–T008 и T012 независимы по файлам. T013–T015 ждут Windows-хост. T009 после T001–T008. T010 после T009 и разрешённого обновления стенда. T011 после push.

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
- T012: отдельного issue нет, закрывается через umbrella #8309. T013–T015: issue ещё не заведены (нужен Windows-хост для проверки); до этого следить по этому списку.
- Umbrella: https://github.com/yshishenya/graf/issues/8309
- T009 и T011 отдельных issues не имеют: закрываются через umbrella #8309 и PR.
