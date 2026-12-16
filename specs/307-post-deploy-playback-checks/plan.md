# План F307 — четыре настоящие послевыкладочные проверки

Спецификация: [spec.md](spec.md) · Контракт вывода: [contracts/post-deploy-output.md](contracts/post-deploy-output.md) · Исследование: [research.md](research.md) · Сценарии: [quickstart.md](quickstart.md)

## Полоса и ворота

- **Полоса:** high-risk product area (deployment, production, данные). Полный путь Spec Kit: specify → clarify (раздел «Решения» в spec.md) → plan → checklist (`checklists/infra.md`, reviewer-owned) → tasks → analyze → taskstoissues → implement → converge.
- **Release/deploy gate:** этот PR выкладку не запускает. Ворота: `infra/scripts/ci-local.sh --fast`, профильные тесты на PostgreSQL, `infra/scripts/cd-remote.sh --dry-run`; GitHub `governance-fast`, `macos-pr`, `pr-metadata` на exact SHA (не блокируют слияние по решению владельца 2026-12-12). Полный CI мастера и выкладку делает основная сессия выпуска.
- **Проверка конституции:** принцип IV (удаление/учёт жизненного цикла) — синтетика удаляется по точному `run_id` штатными скриптами smoke; принцип III (наблюдаемость) — вывод только статусы/счётчики; принцип VI — тесты до реализации; MVP-захват не затрагивается. Нарушений нет.

## Архитектура (минимальная)

Новых служб, миграций, прав БД, переменных окружения с секретами нет. Три новых файла и одна правка выкладки:

1. `apps/server/scripts/post_deploy_playback_checks.py` — четыре подкоманды, запускаются внутри уже существующих контейнеров:
   - `hold-retry` (`rec-media-worker`): находит задачу нормализации синтетической записи и вызывает штатный `record_normalization_failure(reason=worker_interrupted)` в контексте `worker` этого рабочего пространства → `retry_wait`.
   - `observe` (`rec-media-worker`): ждёт `ready` для этой задачи (опрос раз в секунду, потолок), считает попытки по состояниям и канонические файлы.
   - `range` (`rec-api`): выполняет HTTP-запросы `Range` через `httpx` без переходов; токен из приватного файла `0600`, привязанного к `run_id` (`read_private_auth_material`).
   - `snapshot` (`rec-media-worker`, контекст обслуживания `playback_normalization_dispatch`): транзакция `READ ONLY`, четыре условия.
   Чистые функции оценки (`evaluate_range`, `evaluate_observation`, `evaluate_snapshot`, `render_lines`) отделены от ввода-вывода и тестируются без сети.
2. `infra/scripts/run-post-deploy-playback-checks.sh` — оркестратор: `--prepare`, `--verify`, `--cleanup`. Повторно использует существующие `create_test_artifact.py`, `seed_smoke_identity.py`, `issue_smoke_auth_session.py`, `upload_test_artifact.py`, `cleanup_smoke_auth_session.py`, `cleanup_smoke_artifacts.py` ровно так, как их вызывает `run-production-smoke.sh`.
3. `infra/scripts/cd-remote-runtime.sh`:
   - после `production_smoke` и до `media_worker_dispatch_open` — `--prepare` (синтетическая запись → `retry_wait`);
   - блок `required_post_deploy` удалён; после `deployment_complete=1` — `--verify`; итоговая строка `pass` / `pass_with_failed_post_deploy`;
   - `rollback_on_exit`: best-effort `--cleanup`, если подготовка была (FR009).
4. Тесты: юнит (оценки, вывод), интеграция на PostgreSQL (`hold-retry`, `snapshot`, `observe`), контракт выкладки в `test_deployment_readiness_gates.py`.

## Уточнения по итогам независимого ревью

- Токен проверки выпускается заново в `--verify` (Q7); подготовка использует свой токен только для загрузки.
- Оркестратор вызывается только в защищённой форме `if ! …`; код возврата не прерывает выкладку (Q8). `--cleanup` в `rollback_on_exit` вызывается до `compose stop`.
- Снимок backfill с положительной видимостью (Q9). Попытки считаются в контексте `worker` (в контексте обслуживания таблица попыток недоступна).
- Совместимость: `release.sh` (Q10), `release_deploy_measurements.py` молча отбрасывает неизвестные шаги, `release_timing.py` расширяется (T004).

## Бюджет времени

Считается время только самих проверок (Q4): подготовка ≤ 31 с (артефакт 5, личность 15, токен 3, загрузка 5, перевод в «ждёт повтор» 3); проверка ≤ 38 с (токен 4, готовность 12, `Range` 6, снимок 4, очистка 12). Сумма потолков 69 с, но общий бюджет 60 с ограничивает их суммой (`cap_for`) (очистка остатка в начале `--prepare` считается во времени, но вне потолков шагов; очистка после сорвавшейся подготовки — вне бюджета; жёсткий потолок — внешние `timeout` (50 + 3) + (55 + 3) = 111 с, см. Q18); каждая команда идёт под `timeout` = min(свой потолок, остаток из 60 с). Пересоздание воркера и API в бюджет не входит. Превышение → `fail/timeout`. Шаги времени выкладки: `post_deploy_prepare`, `post_deploy_verify`.

## Откат сценария и остаток

Если проверка не стартовала или упала, синтетика убирается `--cleanup` по `run_id`; остаток фиксируется в выводе как `cleanup_residue`. Автоматического повторного запуска нет.

## Что нельзя проверить без production

Первый реальный прогон на production; поведение FFmpeg в боевом образе (доказано F099 T115/F290 отдельно); сеть между контейнерами. В отчёте PR это названо непроверенным.
