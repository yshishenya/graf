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

## Два известных падения (не от Feature 305)

Оба воспроизведены на чистом HEAD (временный worktree без наших правок):

- `tests/contract/test_summary_type_slot_contract.py::…no_unclassified_newest_row_fallback` — тест не знает о файле `cabinet/result_visibility.py` (добавлен в #8176).
- `tests/contract/test_openapi_contract_drift.py::test_runtime_openapi_matches_committed_contract` — в зафиксированном контракте есть `/api/v1/calendar/events/{event_id}/join-target`, которого нет в схеме рантайма.

Два теста `test_local_postgres_test_runner.py` (сценарии с сигналом 130) один раз упали внутри большого прогона, при отдельном запуске файл проходит; это тесты самого раннера.

## Не выполнено

- Живая проверка GRAF Dev (меню, ⌘Q, карточка отсчёта, 5xx): требуется обновление стенда через dev-harness из чистого закоммиченного дерева; не выполнено. Issue #8318.
- Сборка и проверка Windows: недоступны в этой среде.
- Независимая проверка чек-листов Spec Kit (reviewer-owned) не проводилась: спецификация написана после реализации.
- Визуальная проверка окна «Поделиться», длинных подписей в боковом меню и кнопки микрофона в Windows.
- `ruff format --check`: часть изменённых файлов не отформатирована ещё до этих правок; массовое переформатирование не делалось.
- Required GitHub-проверки (governance-fast, macos-pr, pr-metadata) на точном SHA PR.

## Отклонения от процесса

- Реализация выполнена до спецификации (по прямой просьбе владельца). Спецификация, план и задачи записаны ретроспективно.
- Объём в одном PR большой (около 140 файлов); срезы описаны в plan.md.
