# Сценарии приёмки F307

Production в приёмку этого PR не входит (выкладку запускает основная сессия выпуска).

## S1. Чистая логика (без сети)

```sh
cd apps/server && uv run pytest tests/unit/test_post_deploy_playback_checks.py -q
```
Ожидается: оценки `pass/fail/not_applicable` для всех кодов причин, запрет приватных данных в выводе, потолок времени.

## S2. Базовые сценарии на настоящем PostgreSQL

```sh
apps/server/scripts/run_local_postgres_tests.sh --focused -q \
  tests/integration/test_post_deploy_playback_checks.py \
  tests/integration/test_deployment_readiness_gates.py \
  tests/integration/test_playback_normalization_retry.py \
  tests/integration/test_playback_normalization_restart.py \
  tests/integration/test_playback_normalization_backfill.py
```
Ожидается: `hold-retry` переводит синтетическую задачу `queued` в `retry_wait/worker_interrupted`; `snapshot` даёт pass/fail/not_applicable на подготовленных строках и не оставляет записей (транзакция только чтение); контракт выкладки.

## S3. Контракт выкладки и ворота

```sh
infra/scripts/cd-remote.sh --dry-run --branch master
infra/scripts/ci-local.sh --fast
bash -n infra/scripts/run-post-deploy-playback-checks.sh infra/scripts/cd-remote-runtime.sh
```

## S4. Что проверит оператор при первой реальной выкладке

В выводе четыре строки `*_result=` с `pass`/`not_applicable`; `post_deploy_checks_seconds ≤ 60`; `deploy_result=pass`. При `pass_with_failed_post_deploy`: прочитать `*_reason`, остаток синтетики искать по `run_id`.
