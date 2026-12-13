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

- [X] T012 [US4] Д1: единый цвет индикатора записи (красный запись и сбой, желтый ограничение и микрофон выключен, зеленый только «готово»), один источник `CaptureStatusItem.indicatorColor` для плашки, рейки и заголовка окна. Файлы: `Capture/CaptureStatusPresentation.swift`, `CaptureStatusItem.swift`, `CaptureControlViewCore.swift`, `Cabinet/DesktopMeetingShellView.swift`, тест `Shared/Tests/RecordingIndicatorColorTests.swift`. FR-015.
- [X] T013 [US4] Д4: подсказка «Запись короче 30 секунд не сохраняется» рядом с таймером и в плашке, пока запись короткая; правило хранения и остановка не менялись (порог вынесен в `LocalRecordingManifest.shortRecordingThresholdSeconds`). Файлы: `Capture/ShortRecordingHint.swift`, `Shared/Sources/Models/AudioModelCore.swift`, тест `Shared/Tests/ShortRecordingHintTests.swift`. FR-016.
- [X] T014 [US4] У1: значок и цвет состояния записи в рейке, плашке и заголовке окна берутся из одного описания `CaptureStatusPresentation`; подписи меню-бара уже брались оттуда. Тесты `RecordingIndicatorColorTests`. FR-015.
- [X] T015 [US4] У5: `NativeSettingsComboBox.swift` (579 строк) разделен на четыре файла без смены поведения: ядро, поле и обертка, части выпадающего списка, координатор. Проверка: существующие `NativeSettingsComboBoxTests`. FR-017.
- [X] T016 [US4] Н2: меню «Справка» (две существующие страницы сайта `/help`), меню значка в Dock («Начать запись», «Остановить запись», микрофон) и пометка «Запись» на значке, пока запись идет. Файлы: `AppShell/HelpLinks.swift`, `DockRecordingIndicator.swift`, `AppMenuBuilder.swift`, `AppLifecycleDelegate.swift`, тесты `AppMenuBuilderTests`. FR-018.
- [X] T017 [US4] Решение владельца про «ё»: в видимых русских строках macOS везде «е» (в том числе F305: «Идет запись. Завершить и сохранить?»). Тесты, закреплявшие старые строки, обновлены. FR-019.

## Phase 5: Windows

- [X] T008 [US5] Строки индикатора, трея и кнопки микрофона (без сборки). FR-013. (Issue #8317)

## Phase 6: Проверка и закрытие

- [X] T009 Выполнить автоматические проверки из [quickstart.md](quickstart.md), записать результаты в [validation.md](validation.md).
- [ ] T010 Живая проверка GRAF Dev: меню, ⌘Q и микрофон во время записи выполнены 2026-12-13; карточка отсчёта, 5xx и Windows не выполнены, см. validation.md. (Issue #8318)
- [ ] T011 Required GitHub-проверки на точном SHA PR (governance-fast, macos-pr, pr-metadata); убедиться по `scripts/validate-pr-checks.py`.

## Dependencies

T001–T008 и T012–T017 независимы по файлам. T009 после T001–T008. T010 после T009 и разрешённого обновления стенда. T011 после push.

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
- Umbrella: https://github.com/yshishenya/graf/issues/8309
- T009 и T011 отдельных issues не имеют: закрываются через umbrella #8309 и PR.
- T012–T017 добавлены после основной работы; отдельные issues для них не создавались (работа идет под umbrella #8309, `Refs #8309`).
