# F307: доказательства и непроверенное

Дата: 2026-12-15. Ветка `claude/post-deploy-checks-260eef`. Линия: high-risk, полный Spec Kit.
Запись о сборе: без секретов, без содержимого встреч.

## Что запускалось локально (все зелёные, кроме отмеченного)

| Проверка | Результат |
|---|---|
| `tests/unit/test_post_deploy_playback_checks.py` | 19 passed |
| `tests/integration/test_post_deploy_playback_checks.py` на настоящем PostgreSQL (`run_local_postgres_tests.sh --focused`) | 44 passed вместе с retry, restart и backfill (7 новых) |
| `tests/integration/test_post_deploy_playback_orchestrator.py` (подставной `docker`) | 11 passed |
| `tests/integration/test_deployment_readiness_gates.py` | 111 passed |
| `tests/governance` | 2760 passed, 21 skipped |
| `ruff check apps/server`, `compileall`, harness self-test, `shellcheck -S warning` нового скрипта | чисто |
| `infra/scripts/cd-remote.sh --dry-run` | `deploy_result=dry_run` |
| `infra/scripts/ci-local.sh --fast` | **fail только на `speckit-bootstrap --doctor`: на этой машине нет CLI `specify`.** Остальные стадии прогнаны вручную и зелёные. |

## Что НЕ проверено

- Боевого прогона нет (по заданию: выкладку не запускали). Первый реальный запуск
  покажет, укладываются ли потолки подготовки (21 с) и очистки (12 с) в фактическое время.
- Поведение настоящего `docker compose exec` проверено только подставным `docker`.
- Версия `python3` на хосте для команды `report` не сверялась с серверной.
- `.specify` doctor не прошёл из-за отсутствия `specify` (среда, не изменение).

## Остаточные риски

- Очистка может гоняться с циклом перечня воркера (`pickup.py`), если тот успел
  создать запуск для синтетического рабочего пространства.
- Потолки времени — политика; менять их можно только владельцу по измеренным данным.
- «Только чтение боевых данных» точнее: создаётся и удаляется одна синтетическая запись.
