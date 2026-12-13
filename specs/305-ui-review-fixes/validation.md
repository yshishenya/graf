# Validation: Feature 305

Дата: 2026-12-12. Состояние: проверки локальные; GitHub-проверки на точном SHA PR — ожидаются.

## Выполнено

| Проверка | Результат |
|----------|-----------|
| `ruff check src tests` (apps/server) | чисто |
| `node --check` изменённых JS | OK |
| Сервер, unit + contract + integration (admin, список встреч, загрузка) на временном Postgres | 6871 passed, 86 skipped, 2 failed, 19 errors |
| Те же 19 «errors» — браузерные тесты без пакета Playwright | после установки Playwright 1.62 (временная папка, `GRAF_NODE_MODULES`/`NODE_PATH`) все прошли |
| Браузерные тесты, прогон по ключу `browser` | 168 passed, 5 failed только из-за того, что `node` не видел Playwright; с `NODE_PATH` — 7 passed |
| Все 18 файлов, запускающих `.cjs`-тесты, без фильтра | 330 passed, 84 skipped, 0 failed (причины пропусков не разбирались) |
| macOS `swift build` и полный `swift test` | сборка OK; 1590 тестов, 0 падений, 2 пропущено; один тест (`testFocusedKeyboardEventsToggleActAndCloseWithoutGlobalEscape`) требует фокус окна и на загруженной машине может моргнуть |

## После слияния master (head 85204ec1c)

Сервер на временном Postgres: 7250 passed, 124 skipped, 3 failed, 19 errors (ошибки — только отсутствие Playwright в этом запуске). Падения: `test_summary_type_slot_contract` (как ниже) и два теста раннера с сигналом 130. С Playwright 1.62 те же браузерные файлы и `test_local_postgres_test_runner.py`: 470 passed, 84 skipped, 0 failed. `test_openapi_contract_drift` после слияния проходит (исправлен в master).

## Два известных падения до слияния (не от Feature 305)

Оба воспроизведены на чистом HEAD (временный worktree без наших правок):

- `tests/contract/test_summary_type_slot_contract.py::…no_unclassified_newest_row_fallback` — тест не знает о файле `cabinet/result_visibility.py` (добавлен в #8176).
- `tests/contract/test_openapi_contract_drift.py::test_runtime_openapi_matches_committed_contract` — в зафиксированном контракте есть `/api/v1/calendar/events/{event_id}/join-target`, которого нет в схеме рантайма.

Два теста `test_local_postgres_test_runner.py` (сценарии с сигналом 130) один раз упали внутри большого прогона, при отдельном запуске файл проходит; это тесты самого раннера.

## Живая проверка GRAF Dev (2026-12-12)

Стенд обновлён через dev-harness (build → promote → status → smoke) на точный SHA `91f6883757d3`; smoke: pass. Для смены схемы использован отдельный чистый checkout предшественника `edd9a8e6a12c`. Меню прочитано через Accessibility API (скриншоты в среде недоступны):

- системное меню приложения целиком на русском («Правка», «Вид», «Окно», «Выйти из GRAF Dev ⌘Q»);
- меню «Запись»: «Начать запись ⇧⌘R», «Остановить запись ⇧⌘S», «Выключить микрофон ⇧⌘M»; без записи «Остановить» и «Выключить микрофон» недоступны, «Начать» доступно;
- «Закрыть ⌘W» в меню «Окно» есть (без открытого окна недоступно).

### Проверка во время записи (2026-12-13)

Короткая (меньше 30 секунд) тестовая запись в GRAF Dev по разрешению владельца, без постороннего звука. Сборка GRAF Dev та же, что в разделе выше (SHA `91f6883757d3`; более поздние коммиты меняют только документы и слияния). Через Accessibility API:

- запись запущена кнопкой «Начать запись системного звука»; в панели «Идет запись. Кнопка остановки доступна.», в меню «Запись»: «Начать запись» недоступно, «Остановить запись ⇧⌘S» и «Выключить микрофон ⇧⌘M» доступны;
- пункт меню «Выключить микрофон» сработал: пункт стал «Включить микрофон ⇧⌘M», в панели «Идет запись · микрофон выключен», кнопка «Включить микрофон в записи GRAF. Системный звук продолжает записываться.»;
- «Выйти из GRAF Dev» во время записи показывает окно «Идёт запись. Завершить и сохранить?» с кнопками «Продолжить запись» и «Завершить и выйти»; после «Продолжить запись» приложение осталось запущено, запись не прервалась;
- запись остановлена, панель показывает «Запись остановлена», в меню снова доступно «Начать запись». Запись короче 30 секунд по правилам приложения не сохраняется.

## Независимая проверка чек-листа (2026-12-13)

Чек-лист `checklists/ui-review.md` проверил независимый агент (отчёт `checklists/ui-review-report.md`). Найдены и исправлены:

- шрифты 10–11px на публичных страницах (`article.css`, `content.css`) подняты до 12px;
- фикстура `tests/fixtures/settings_visual_ui_harness.py` передавала удалённый параметр `show_account_navigation`; параметр убран;
- подпись ёмкости в `billing.py` сравнивала с латинским `TB` вместо «ТБ»; исправлено, ожидание теста `15 ГБ` обновлено.

После правок прогнан набор из 12 файлов, связанных с настройками, публичной навигацией, оплатой и браузерными проверками: 548 пройдено; единственный сбой (ожидание `15 GB`) исправлен, повторный прогон 162 пройдено.

Замечания проверяющего, разобранные без изменения кода:

- Выход при установке обновления: обновление приложения откладывается, пока идёт запись (`AppUpdateController.updateProtectedWork`, `AppUpdateRelaunchGate`), поэтому окно подтверждения от обновления во время записи не появляется.
- Названия встреч в журнале аудита админки: администратор рабочей области и раньше видел названия в списке файлов (`files.html` на master), запрос ограничен этой же рабочей областью (`admin/names.py`), новых данных не раскрывается.
- «Микрофон на паузе» в Windows (`AppMain.cpp:3744`) оставлено: на строку опирается существующий тест; смена текста вместе с тестом отнесена к проверке Windows.


- Живая проверка карточки «записывать после отсчёта» (пауза при наведении) и текста при 5xx: не выполнена, для 5xx пришлось бы останавливать общий сервер, для карточки нужна встреча в календаре. Обе вещи покрыты автоматическими тестами: текст при 5xx — `DesktopCabinetWorkspaceTests.testServerErrorsAreNotPresentedAsMissingInternet` и сквозной сценарий со стенд-ответом сервера в том же файле; пауза отсчёта — тесты `effectiveDeadline`. Issue #8318 остаётся открытым до живой проверки этих двух пунктов и проверки Windows.
- Сборка и проверка Windows: недоступны в этой среде.
- Независимая проверка чек-листов Spec Kit (reviewer-owned) не проводилась: спецификация написана после реализации.
- Визуальная проверка окна «Поделиться», длинных подписей в боковом меню и кнопки микрофона в Windows.
- `ruff format --check`: часть изменённых файлов не отформатирована ещё до этих правок; массовое переформатирование не делалось.
- Required GitHub-проверки (governance-fast, macos-pr, pr-metadata) на точном SHA PR.

## Срез «окно подтверждения, поиск по расшифровке, список» (T030–T033, 2026-12-13)

Ветка `claude/305-cabinet-confirm-dialog`, изменения только в кабинете (сервер, без API и данных).

| Проверка | Итоговая строка |
|----------|-----------------|
| `bash scripts/run_local_postgres_tests.sh --focused` по 15 файлам (cabinet web shell, confirm dialog, sharing, settings, static assets, js parts, accessibility, ui text, theme, detail reference, meeting detail, focus indicators, meeting progress) с Playwright 1.62 | `356 passed, 2 warnings in 111.00s (0:01:51)`, `postgres_test_phase=focused status=pass` |
| `python3 -m ruff check src tests` (apps/server) | `All checks passed!` |
| `python3 -m ruff format --check` по новому `tests/contract/test_cabinet_confirm_dialog_contract.py` | `1 file already formatted` (остальные изменённые файлы не были отформатированы и на master) |
| `python3 apps/server/scripts/build_cabinet_js.py --check` | без вывода, код 0 |
| `node --check` для `confirm-dialog.js`, `transcript-search.js`, `summary-sharing.js`, `settings-autosave.js`, `cabinet.js` и четырёх `.cjs` тестов | ok |
| `confirm-dialog.test.cjs`, chromium и webkit | `confirm dialog: labels, focus trap, Escape, backdrop, queue, data-confirm passed` |
| `transcript-search.test.cjs`, chromium и webkit | `transcript search: case, yo-folding, navigation, no markup change, refresh passed` |
| `meeting-list-search-loading.test.cjs`, chromium | `meeting list search loading: rows stay, dimmed, no skeleton, no height jump passed` |
| `local-recording-handoff.test.cjs`, chromium | `local recording handoff: one-shot refresh, placeholder, filters, selection, focus, retry and no resurrection PASS` |
| `sharing-owner.test.cjs` (через `test_meeting_sharing_parity_ui.py`) | входит в 356 passed; светлые прогоны идут через системный запрос (запасной путь), тёмные через новое окно |
| `python3 scripts/validate-changelog-fragments.py` | `changelog-fragments: OK` |

Не проверено:

- Живой кабинет в браузере и скриншоты: не делались.
- Подсветка совпадений поиска проверена в chromium и webkit; в Firefox не запускалась.
- Окно подсказки по клавишам плеера проверено разметкой (`tests/unit/test_cabinet_web_shell.py`); открытие кнопкой в реальном браузере отдельным тестом не закрыто.
- Переименование спикера прямо в тексте расшифровки не сделано.
- GitHub `governance-fast`, `macos-pr`, `pr-metadata` на точном SHA PR: ожидаются.

## Публичный сайт: Д17 и Д20 (2026-12-13)

- Набор `bash scripts/run_local_postgres_tests.sh --focused` на 9 файлах (`test_public_macos_installer.py`, `test_public_windows_feed.py`, `test_public_landing.py`, `test_public_landing_contract.py`, четыре файла аналитики скачивания и `test_referral_landing.py`): 204 passed, итог `postgres_test_phase=focused status=pass`.
- `ruff check src tests`: All checks passed. `ruff format --check` на двух новых файлах (`macos_installer.py`, `test_public_macos_installer.py`): чисто; остальные затронутые файлы были не отформатированы и до правки, не переформатировались.
- Вид иллюстрации и страницы скачивания измерен в браузере (Playwright, без снимков экрана) на ширинах 1440, 1024, 768, 390 и 320 px: нет горизонтальной прокрутки, текст иллюстрации не мельче 12 px, блоки не выходят за рамки. Глазами вид не смотрели.
- На странице скачивания версия и размер читаются из самого `graf.pkg`; на закоммиченной копии установщика страница показала версию из пакета и размер 6,3 МБ. Боевой файл на сервере не проверялся.

## Доработка macOS: цвета, 30 секунд, Справка, Dock, «ё» (2026-12-13, T012–T017)

Автоматические проверки: `swift test --package-path apps/macos` — `Executed 1599 tests, with 10 tests skipped and 0 failures` (до правок на чистом master было 1587 тестов, 10 пропущено, 0 сбоев; добавлено 12 тестов).

- Д1/У1: `RecordingIndicatorColorTests` (цвет записи, ограничения, микрофона, сбоя; зеленый не используется для записи; подписи плашки и меню-бара совпадают).
- Д4: `ShortRecordingHintTests` (подсказка видна только при короткой идущей записи, запас 3 секунды; порог 30 секунд и 1 440 000 кадров совпадают с прежним правилом хранения).
- Н2: `AppMenuBuilderTests` (меню «Справка» последнее и с двумя пунктами; ссылки справки без параметров и логина; меню Dock повторяет состояние меню «Запись»; значок Dock только при идущей записи).
- У5: разделение файла проверено существующими `NativeSettingsComboBoxTests` в общем прогоне.
- «ё»: тесты, закреплявшие старые строки, обновлены; в видимых строках `apps/macos` не осталось «ё».

Не выполнено (приложение не запускалось): внешний вид красного индикатора и подсказки «короче 30 секунд» в заголовке окна и плашке, размещение подсказки в узком окне, меню «Справка» и открытие ссылок в браузере, меню и значок «Запись» на значке в Dock, работа выпадающего списка после разделения файла в живых окнах. Это остается в T010 для проверки в GRAF Dev.

## Отклонения от процесса

- Реализация выполнена до спецификации (по прямой просьбе владельца). Спецификация, план и задачи записаны ретроспективно.
- Объём в одном PR большой (около 140 файлов); срезы описаны в plan.md.

## Windows: тексты и правило «е вместо ё» (2026-12-13, задача T040)

Сборка и запуск приложения Windows здесь невозможны. Но CMake-проект переносим: на macOS собираются и запускаются 54 теста, которые не требуют Windows (`cmake -S apps/windows -B /tmp/graf-win-build`, `cmake --build`, `ctest`). Среди них тесты текстов (`RecordingOutcomeTextTests`, `WindowsAppUpdateTests`, `RecordingIndicatorTests`) и тест `RecordingIndicatorTests`, который читает исходники `AppMain.cpp` и `WindowsTray.cpp` как текст и проверяет порядок вызовов.

| Проверка | Результат |
|----------|-----------|
| `ctest` по всей переносимой сборке `apps/windows` на macOS | 100% tests passed, 0 tests failed out of 54 |
| `WindowsAppUpdateTests` с новой проверкой `testUpdateDetailIsPlainLanguage` (все сочетания состояния и причины, без «ё», без слов «утвержд», «поставщик», «зарегистрирован», «канал»); проверка намеренно ломалась и падала, затем была возвращена | Passed |
| `RecordingIndicatorTests` (добавлены «Идет запись» и «Идет запись · микрофон выключен») | Passed |
| `apps/server/tests/contract/test_windows_ui_text_contract.py` (в видимых строках `apps/windows/RecApp` нет «ё»; нет сырых ID в подтверждении «Назначить и отправить»; нет языка приемки в окне обновлений); запуск `pytest --noconftest`, без базы | 5 passed; при возвращенной «ё» в `RecordingIndicator.cpp` падал (2 failed) |
| `scripts/validate-changelog-fragments.py` | changelog-fragments: OK |

Не проверено и не могло быть проверено здесь: компиляция `AppMain.cpp`, `WindowsTray.cpp`, `WebView2Host.cpp`, `ExportSavePanel.cpp`, `NativeCapture.h` с настоящими Windows-заголовками (в них менялись только строки и одно подтверждение в `AppMain.cpp`), тесты `Native*`, `AppMain*UiLaunch.inc` (их текстовые ожидания обновлены, но запуск возможен только на Windows), вид окон, помещается ли шаговый текст в окно доступа к микрофону, чтение строк экранным диктором.

Оставлено без изменений: тестовые данные «Моё тестовое пространство» в `DesktopUploadRecoveryTests.cpp` (это ответ сервера в тесте, а не строка интерфейса), комментарии для разработчиков с «ё», `README` в `apps/windows`. Слов, где «ё» меняет смысл («всё»/«все», «чём»/«чем»), в видимых строках Windows нет. Строка «Микрофон на паузе. Системный звук продолжает записываться.» (`AppMain.cpp:3747`) не менялась: на неё опирается `AppMainStorageWarningUiLaunch.inc`, который запускается только на Windows.
