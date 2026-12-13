# Ревью чистки кода: PR 8301 и PR 8338

Дата: 2026-12-13. Проверено на `origin/master` = `da49fcef3` (оба PR уже в нём).
Чистая копия: отдельный `git worktree`, без правок из рабочих папок.

## Что сделано

**PR 8301 — удалён мёртвый код** (коммит `e6a975ac7`, 52 файла, −1136 строк):

- сервер: неиспользуемые функции и классы в `api`, `auth`, `billing`,
  `cabinet`, `calendar`, `db`, `deletion`, `domain`, `ingest`, `outcomes`,
  `processing`, `product_analytics`, `readiness`, `storage`;
- удалены целые файлы: `domain/reasons.py`, `ingest/authorization.py`,
  `apps/macos/Shared/Sources/TwoBrainRecShared.swift`,
  `apps/macos/Shared/TestPlans/ContractValidationPlan.swift`;
- macOS: шифрование локального буфера, которое нигде не вызывалось, и
  связанные тесты;
- Windows: два неиспользуемых метода очереди загрузки
  (`DesktopUploadQueueService.{h,cpp}`).

**PR 8338 — разделение файлов и мелкие защиты** (коммит `482439e60`):

- `api/cabinet.py` разделён: комментарии вынесены в `api/cabinet_comments.py`
  (перенос, не удаление);
- три независимых блока `cabinet.js` вынесены в `notification-inbox.js`,
  `storage-packages.js`, `result-visibility.js`;
- сбои удаления теперь пишутся в журнал (без текста ошибок и содержимого);
- список событий приёма в памяти ограничен последними 1000.

## Как проверено

Все проверки — на чистой копии `da49fcef3`.

| Проверка | Итог |
| --- | --- |
| `git grep -w` по каждому удалённому имени (apps, infra, scripts, .github) | 70 имён: 0 совпадений. Остальные 38 совпадений — перенесённые в 8338 функции и общие слова (`close`, `load`, `text`), см. отчёт ниже |
| `run_local_postgres_tests.sh --focused tests/unit tests/contract` | 7330 прошли, 2 упали, 19 ошибок. 19 ошибок — в браузерных тестах: в чистой копии не было `npm ci`; после установки те же файлы и два упавших теста: 226 прошли, 0 упали. `test_openapi_contract_drift.py`: 10 прошли. Два упавших теста (`test_result_view_admission`, `test_result_period_context`) добавили коммиты F273 уже после обоих PR (`4e3d953bc`, `8fc13a804`). Прошли при повторе, но в CI на master падают |
| Независимый агент | `VERDICT: NO HIDDEN CALLERS FOUND` (текст ниже). Не запускал браузерные тесты, тесты с базой и тесты macOS; Windows проверен только чтением |
| `ruff check apps/server` | чисто |
| `ruff check` без пути | 77 замечаний, все в `tests/governance/`, `scripts/validate-release-train.py`, `.specify/…`; ни один файл не менялся в этих PR |
| `swift build --build-tests` | успешно |
| `release-full` на `482439e60` и `d0442876b` | красный, одни и те же 50 тестов в 9 файлах; ошибок `ImportError`, `AttributeError`, `NameError` нет |
| `release-full` на `da49fcef3` (проверенный master) | красный, 52 теста: `test_activation_restore_replay` (34), `test_activation_product_drain` (7), `test_result_view_*` и `test_result_projection_session` (11). Все — работа F273. Ошибок отсутствующих имён нет, ни одно из 70 удалённых имён в логе не встречается |

Master за время проверки ушёл вперёд (`1303ade06`). Проверенный SHA — `da49fcef3`.

## Что оставлено и почему

| Пункт | Почему оставлен | Кто решает |
| --- | --- | --- |
| Старые форматы очереди Windows `desktop-upload-queue.v2/.v3` и перенос хранилища (`legacy.originals`) | Windows F200 ещё не выпущен, данных старого формата, скорее всего, нет. Но код написан вручную, сильно связан с сотнями строк тестов, а собрать Windows на этом Mac нельзя. F200 активно правят другие сессии | Владелец F200 (Windows) |
| macOS `ProductActivationAnalyticsReporter` | Подключён в `ContentView`, по умолчанию «согласие не получено». Это часть спецификации 096 / F273, её ведёт другая сессия | Владелец F273 |
| Повторное вычисление SHA-256 в macOS | Это проверки целостности. Без замеров убирать нельзя | Владелец macOS |
| Поле `Settings.smoke_organization_id` | Нигде не читается, но проверяется как тройка с соседними полями | Владелец сервера |
| Метки «legacy» в данных | В основном живая совместимость: перенос старых ячеек и заполнение при чтении | Владелец данных |
| Вход по заголовкам (`TWOBRAIN_LEGACY_HEADER_AUTH_ENABLED`) | Правка «включать только явным флагом» лежит в рабочей папке, не закоммичена. Нужно поправить ещё тесты, которые собирают свои настройки | Владелец сервера |
| Разбиение `cabinet.js` на части со сборкой скриптом | Закоммичено локально (`3cf04f6a4`), в мастер не слито | Владелец кабинета |

## Падения, не связанные с удалением

- `release-full` на `482439e60` (50 тестов): `test_activation_restore_replay`,
  `test_activation_product_drain`, `test_billing_review_regressions`,
  `test_deployment_restore_safety`, `test_billing_usability`,
  `test_billing_clarity`, `test_summary_type_slot_contract`,
  `test_result_view_admission`. Причины в логах: `docker image inspect`
  на раннере, несовпадение регулярного выражения, сравнение текста.
  На `da49fcef3` после правок других сессий остались только падения F273
  (см. таблицу выше). Ни одна не вызвана отсутствием удалённого имени.
- Известные до чистки: `test_runtime_outcome_query_owner_inventory_has_no_unclassified_newest_row_fallback`,
  два нестабильных теста `test_local_postgres_test_runner`.

## Windows

Собрать Windows на этом Mac нельзя. Проверка C++ — только чтением кода и поиском.
Правильность подтверждает лишь GitHub-проверка «Windows x64 diagnostic tests».

## Независимая проверка

Свежий агент искал скрытые вызовы: динамические обращения, строки с путями
модулей, шаблоны, JS, OpenAPI, Swift, C++. Итог дословно:

`VERDICT: NO HIDDEN CALLERS FOUND`

Он проверил разбор всех `.py` файлов (импорты, атрибуты, `monkeypatch`,
строки с путями модулей), совпадение `create_app().openapi()` со спецификацией,
подключение трёх новых скриптов в `base.html` и роутера комментариев в
`main.py`, сборку Swift. Не проверял: браузерные тесты (позже прогнаны мной,
226 прошли), тесты с базой, запуск тестов macOS, сборку Windows.
Мелочь, не вызовы: в комментариях Windows (`RecordingDeletionBridge.{cpp,h}`,
`DesktopDeletionProtocolTests.cpp:750`) остались устаревшие номера строк
`cabinet.js`.

## Ждёт владельца

1. Старые форматы очереди Windows (v2/v3) и перенос хранилища — убрать
   отдельным PR, проверив Windows-сборкой на GitHub. Рекомендую убрать, решает
   владелец F200.
2. `ProductActivationAnalyticsReporter` в macOS — не трогать до конца
   спецификации 096. Решает владелец F273.
3. Вход по заголовкам — закоммитить правку «только по явному флагу» после
   исправления тестов с собственными настройками. Рекомендую сделать. Решает
   владелец сервера.
4. Разбиение `cabinet.js` на части — отправить PR. Рекомендую сделать.
5. Красный `release-full` из-за F273 (`result_view_*`, `activation_*`) — чинит
   владелец F273 обычным PR.
6. `ruff check` без пути даёт 77 замечаний в `tests/governance/` и
   `.specify/` — решить, входят ли они в обязательную проверку.
