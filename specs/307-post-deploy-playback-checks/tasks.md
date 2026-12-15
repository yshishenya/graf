# F307 — задачи: четыре настоящие послевыкладочные проверки

Источники: [spec.md](spec.md), [plan.md](plan.md), [contracts/post-deploy-output.md](contracts/post-deploy-output.md), [quickstart.md](quickstart.md). Полоса: high-risk. Umbrella: #6501 (`Part of`).

## Этап 1 · Основание

- [X] T001 Сверить решения Q1–Q6 из `specs/307-post-deploy-playback-checks/spec.md` с реальным кодом выкладки и записать результат сверки в `specs/307-post-deploy-playback-checks/validation.md`. (Issue #8421)

## Этап 2 · US1 (P1): единый итог выкладки

- [X] T002 [US1] Написать до реализации регрессии контракта выкладки в `apps/server/tests/integration/test_deployment_readiness_gates.py`: порядок prepare/verify относительно `production_smoke`, `media_worker_dispatch_open`, `deployment_complete=1`; отсутствие `required_post_deploy`; `deploy_result=pass_with_failed_post_deploy` и код 1; очистка в `rollback_on_exit`. (Issue #8421)
- [X] T003 [US1] Написать тест оболочки с подменой команд в `apps/server/tests/integration/test_deployment_readiness_gates.py` (потолки и `timeout`; stderr не в журнале; токен 0600 и имя файла содержит точный `run_id`, а флага `--token` нет; ненулевой код не обрывает выкладку; очистка вызывается с точным `run_id`, в том числе из `rollback_on_exit` и при остатке от прежнего прогона по файлу состояния; искажённый вывод даёт `fail/check_error`) и создать оркестратор `infra/scripts/run-post-deploy-playback-checks.sh` (`--prepare`, `--verify`, `--cleanup`) с потолками `timeout` и общим бюджетом 60 с; повторно использовать существующие скрипты smoke. (Issue #8421)
- [X] T004 [US1] Подключить оркестратор в `infra/scripts/cd-remote-runtime.sh`: prepare после `production_smoke`; verify после записи «выложено»; удалить строки `required_post_deploy`; итоговые строки; best-effort cleanup в `rollback_on_exit`; добавить новые имена шагов времени (`post_deploy_prepare`, `post_deploy_verify`) в закрытые списки `DEPLOY_STEPS` в `scripts/release_timing.py` и `STEPS` в `scripts/release_deploy_measurements.py` и в их тесты в `tests/governance/`; проверять вывод оркестратора по Q13 (ровно одна строка на проверку, значение из списка) (`release_deploy_measurements.py` неизвестные шаги отбрасывает молча, но `release_timing.py` их отвергает); защитить вызовы оркестратора от `set -e` (Q8); `--cleanup` в `rollback_on_exit` до `compose stop`. (Issue #8421)

**Независимая проверка US1:** сценарии S2 (контракт) и S3 quickstart.

## Этап 3 · US2 (P1): повтор, Range и очистка на одной синтетической записи

- [X] T005 [US2] Написать до реализации юнит-тесты `apps/server/tests/unit/test_post_deploy_playback_checks.py` (оценки `evaluate_range`/`evaluate_observation`/`evaluate_cleanup` (включая `cleanup_residue` и `attempt_residue`), вывод без приватных данных, закрытый список причин) и интеграционные тесты `apps/server/tests/integration/test_post_deploy_playback_checks.py` на PostgreSQL для `hold-retry` и `observe`. (Issue #8422)
- [X] T006 [US2] Реализовать `hold-retry`, `observe`, `range` и вывод в `apps/server/scripts/post_deploy_playback_checks.py`. (Issue #8422)

**Независимая проверка US2:** S1 и S2.

## Этап 4 · US3 (P2): снимок backfill только на чтение

- [X] T007 [US3] Написать до реализации интеграционные тесты `snapshot` в `apps/server/tests/integration/test_post_deploy_playback_checks.py`: четыре условия, `not_applicable` без запусков, `fail` при нарушении, транзакция только чтение (запись отклоняется). (Issue #8423)
- [X] T008 [US3] Реализовать `snapshot` в `apps/server/scripts/post_deploy_playback_checks.py`. (Issue #8423)

**Независимая проверка US3:** S2.

## Этап 5 · Завершение

- [X] T009 Обновить `docs/agent-guidance/release-and-validation.md` (что печатает выкладка, итог `pass_with_failed_post_deploy`, кто что делает) и пометить в `specs/290-post-release-hardening/post-deploy-procedures.md` и `tasks.md` T009/T010 передачу в F307. (Issue #8424)
- [X] T010 Добавить `changes/unreleased/F307.yaml`. (Issue #8424)
- [X] T011 Converge: сверить `tasks.md` с реализацией, записать доказательства и непроверенное в `specs/307-post-deploy-playback-checks/validation.md`, открыть PR. (Issue #8424)

## Зависимости

T001 → T002 → T003 → T004. T005 → T006. T007 → T008 (после T006: общий файл). T004, T006, T008 → T009 → T010 → T011. Параллельных кодовых задач нет (общие файлы).
