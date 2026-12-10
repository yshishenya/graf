# F302 — задачи

- [X] T001 [US1] Зафиксировать снимок готового кандидата и политику свежести в `scripts/release_candidate_state.py`; тесты `tests/governance/test_release_ready_candidate.py` покрывают отсутствие, истечение, подмену SHA/кандидата/доказательства/digest. (FR-001, FR-003, SC-002)
- [X] T002 [US1] Разделить `scripts/release.sh` на `prepare` и `deploy` с общими функциями; старый путь `--deploy` остаётся композицией. (FR-002, FR-004, FR-007, SC-001, SC-004)
- [X] T003 [P] [US2] Подтверждение кеша серверных образов по точному SHA в `infra/scripts/release-images.py` и приём снимка в `infra/scripts/cd-remote.sh` без пересборки. (FR-002, FR-004)
- [X] T004 [US2] Раздельные метки времени подготовки и выкладки в `scripts/release_timing.py` и отчёте `scripts/release_metrics.py`. (FR-005)
- [ ] T005 [US2] Приёмка: три последовательных серверных выпуска готового кандидата, замер p95 ≤ 5 минут, откат пути при превышении; публикация и лента проверяются как сегодня. (FR-006, SC-003)
- [X] T006 [P] Документация: `docs/agent-guidance/release-and-validation.md` — два режима, границы, когда кандидат `stale`. (FR-003, FR-007)

Примечание к приёмке: новый SHA вводится, чтобы проверки запускались одним прогоном без дублей. Содержимое спецификации не меняется.

Проверки: новый коммит устраняет дублирующий запуск на том же SHA; содержание не меняется.

Полоса проверки: `release-deploy`. Локальные проверки — `quickstart.md`; обязательные проверки PR — governance-fast, macos-pr и pr-metadata на точном SHA; допуск к выкладке — слияние, новый кандидат и один release-full.

Приёмка 2026-12-10: снимок готового кандидата и проверка `deploy:ready` вышли в выпуске `v2026.12.10.4` (source `fed3cf5df`). Сначала дефект порядка функций был воспроизведён на реальном прогоне и исправлен (#8248); затем единственный Full [48581812002](https://github.com/yshishenya/graf/actions/runs/48581812002) прошёл, выкладка 490 с, health ready, публичный ZIP совпал с ассетом GitHub, лента Sparkle отдаёт версию. T002 (полное разделение режимов), T003 (digest серверных образов) и T005 (три выпуска p95 ≤ 5 минут) остаются открытыми.

Реализация 2026-12-10: `scripts/release.sh prepare <версия>` — явный первый режим (до решения go и снимка готового кандидата), `release_metrics.py` печатает `driver_phase` с отдельными prepare_seconds и deploy_seconds. Тест на раздельное время добавлен. T003 (digest серверных образов) и T005 (три выпуска p95) остаются открытыми.

Реализация 2026-12-10 (T003): `release-images.py` получил `cache-images` (собрать оба образа для точного SHA в отдельном worktree и положить в кеш, не создавая попытку) и `cache-status --expect` (подтвердить кеш и сравнить digest). `scripts/release.sh prepare` вызывает `cd-remote.sh --prepare-images`, пишет digest образов в снимок, а `cd-remote.sh` при выкладке перепроверяет снимок и сверяет digest с кешем хоста до production-действий. Тесты: `tests/governance/test_release_images.py`, `test_release_ready_candidate.py`, `test_release_timing.py`.
