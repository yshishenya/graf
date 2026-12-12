# Отчёт независимой проверки: F305 (чек-лист ui-review)

Проверяющий не автор. Только чтение кода и документов, тесты не запускались.
База сравнения: `git merge-base HEAD origin/master`. Первый проход: 15 отмечено, 2 не отмечено (CHK012, CHK015).

## Повторная проверка (коммиты 31060b97b, c0b076217)

Итог: 16 отмечено, 1 не отмечено (CHK015).
- Дефект 1 (шрифты) исправлен: 12px в article.css и content.css, повторный разбор всех css и html в `public` меньше 12px не находит. CHK012 отмечен.
- Дефект 2 (фикстура) исправлен: все аргументы вызова есть в сигнатуре `render_settings_page`.
- Дефект 3 (ТБ) исправлен, тест обновлён на «15 ГБ».
- Замечания 4-6 разобраны в validation.md без изменения кода. Разбор принят как объяснение, но Windows-замечание остаётся.
- CHK015 остаётся открытым: заявление про Windows в release_notes F305.yaml не подкреплено ни тестом, ни ручной проверкой. Запись «не выполнено» честна, но этого пункта не закрывает.

Ниже первоначальный отчёт (часть дефектов уже исправлена, см. выше).

## Найденные дефекты

1. Шрифты меньше 12px остались на публичных страницах (CHK012). `public/static/public/article.css:4` (11px), `article.css:10` и `content.css:22` (10px, мобильный блок). FR-009 требует не меньше 12px на публичных страницах; правился только `landing.css`.
2. Сломанная фикстура браузерных тестов (CHK015). `apps/server/tests/fixtures/settings_visual_ui_harness.py:129` передаёт `show_account_navigation=False`. Параметр удалён из `render_settings_page` (`cabinet/rendering.py:552-576`, `**kwargs` нет), значит любая категория настроек на этой фикстуре даст TypeError (ответ 500). Это ломает `settings-consistency.test.cjs` и `platform-copy.test.cjs`. Их не запускает ни один Python-тест, поэтому они не попали в прогон «330 passed».
3. Малое: `cabinet/web_routes/billing.py:1087` сравнивает с латинским `"TB"`, хотя список единиц теперь кириллический (`"ТБ"`). При значении от 1000 ТБ цикл не остановится на последней единице. На практике недостижимо, но расходится с `cabinet/rendering.py:126` и `admin/presentation.py:476`, где сделано верно.
4. Малое, непротиворечие: `apps/windows/RecApp/AppMain.cpp:3744` по-прежнему пишет «Микрофон на паузе», а остальные строки стали «Выключить/Включить микрофон». Текст оставлен из-за теста `AppMainStorageWarningUiLaunch.inc:35`, план это признаёт. Название разное в разных местах.
5. Замечание, не дефект: `admin/names.py` и `audit.html:81` теперь показывают в журнале аудита названия встреч (раньше были идентификаторы). Названия уже были видны в карточке файла админки, но стоит осознанно принять это решение владельцем (product-gates: audit — metadata-only).
6. Замечание: подтверждение выхода во время записи не различает выход, запрошенный обновлением Sparkle, от выхода пользователя (`QuitConfirmationPolicy.decision`, `relaunchRequested` покрывает только перезапуск самим приложением). Живая проверка системного выхода (выключение, выход из учётной записи) не выполнена, есть только юнит-тесты.

## Доказательства по пунктам

- CHK001: tasks.md T001–T010 соответствуют FR-001..FR-014 и issue 8309–8318 (все найдены через `gh issue view`, T009/T011 без отдельных issue, это записано). T004 не сделана и честно отмечена `[ ]`; T010/T011 открыты и описаны так же в validation.md.
- CHK002: удалён `account_navigation.html` (`git diff --diff-filter=D`); заглушки меню профиля убраны (`cabinet/components/sections.html`, блоки «Решение проблем», «Документация», disabled-кнопки); `dismissStatus` убран из `cabinet.js`; Linux убран из `download.html`. Ссылок на `account_navigation`/`account_active` в `src` не осталось.
- CHK003: `changes/unreleased/F305.yaml` по схеме совпадает с соседними фрагментами, написан по-русски простым языком, `issue: 8309` существует (umbrella T000 фичи 305), `known_limitations` честные.
- CHK004: срок 8 секунд не менялся; тесты `DesktopNotificationPromptLifecycleTests.testPromptWithoutHoverStillAutoStartsAfterEightSeconds`, `testPromptCountdownStandsStillWhileHoveredAndResumesWithSameRemainder`, `...KeyboardFocus...`; `DesktopNotificationPresenter.swift` `promptDeadline`, `DesktopNotificationCardPresenter.swift` `allowsHold` и `effectiveDeadline`. Запись по тишине остаётся (`expired == 1`).
- CHK005: шаблон `billing_checkout_content.html` не в diff; других изменений согласия нет.
- CHK006: в billing затронуты только опечатки («проверите» на «проверьте»), ссылки `/account/security` на `/settings/account` и подписи единиц `_capacity_label`; логика, суммы, `return_to` не менялись.
- CHK007: изменённые строки сохраняют разное написание (ГРАФ на публичных страницах, GRAF в кабинете); «ё» в добавленных строках только в докстрингах Python, не в тексте для пользователя; тесты `test_cabinet_ui_text.py:44`, `test_admin_presentation.py:85-87`.
- CHK008: все 11 POST-форм админки несут `csrf_field_name` (число форм равно числу вхождений в каждом шаблоне), все 9 POST-маршрутов в `admin/web.py` имеют `WebCSRFDependency`; подтверждение проверяется на сервере (`web.py:494, 634, 671, 773, 883`), чекбоксы `required` в шаблонах; тесты `test_admin_web_forms.py` (`test_meeting_detection_forms_carry_csrf_token_and_post_passes`, `test_membership_form_requires_confirmation_and_shows_result_messages`).
- CHK009: в адрес идёт только короткий код, текст берётся из фиксированного словаря `ERROR_TEXT` (`admin/presentation.py:381`, `admin/templates.py:149`), запасной вариант `action_failed`; в `cabinet.js:7127` тексты ошибок загрузки фиксированные; `_ui_state_text` скрывает неизвестные внутренние значения.
- CHK010: `QuitConfirmationPolicy` (системные причины shut/rest/rlgo/logo не спрашивают, кнопка по умолчанию «Продолжить запись»), вызов в `AppLifecycleDelegate.applicationShouldTerminate`; `QuitConfirmationPolicyTests` (8 тестов); живая проверка 2026-12-13 в validation.md. Системный выход вживую не проверялся (см. замечание 6).
- CHK011: новые кнопки с `aria-label` по-русски в `sections.html`, `notification_inbox.html`, шаблонах админки («Это не программа для встреч: …», «Отозвать приглашение: …»), закрытие окон («Закрыть окно подключения» и др.); в macOS добавлена `setAccessibilityHelp` для флажка запоминания; `AppControlAccessibilityTests` обновлены.
- CHK013: «Поделиться» — `summary-sharing.js:355` (Escape вызывает `close()`), тест `sharing-owner.test.cjs:145, 167, 256` проверяет закрытие и возврат фокуса на `data-share-dialog-open`. «Экспорт и файлы» — `cabinet.js` ~8730: обработчик `cancel` вызывает `close()` с `restoreMeetingActionFocus(returnFocus)`; отдельного теста на Escape для экспорта нет, доказательство только по коду и родному поведению `<dialog>`.
- CHK014: `web_routes/settings.py:1342-1360, 1705-1714` (307 с сохранением строки запроса); `tests/contract/test_account_routes.py` `test_old_account_addresses_redirect_to_the_single_account_page` (8 адресов, с запросом и без); тест `test_billing_return.py` обновлён.
- CHK016: validation.md перечисляет карточку отсчёта, 5xx, Windows, визуальную проверку «Поделиться», `ruff format`, GitHub-проверки, признаёт, что чек-лист не проверялся и что реализация шла до спецификации; два падения на чистом HEAD описаны. Замечание: для живой проверки 2026-12-13 не указан SHA сборки.
- CHK017: `git diff -- apps/windows` содержит 3 файла, меняются только строки (`AppMain.cpp`, `RecordingIndicator.cpp`, `WindowsTray.cpp`); условия и состояния не затронуты. Тесты Windows, которые сравнивают старые фразы, не затронуты (`RecordingIndicatorTests.cpp:1165` сравнивает другой статус).
