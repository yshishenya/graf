# Контракт вывода послевыкладочных проверок (F307)

Выводит `infra/scripts/run-post-deploy-playback-checks.sh --verify` в стандартный вывод выкладки.

```text
automatic_retry_result=pass|fail|not_applicable
automatic_retry_reason=<код>          # только если не pass
backfill_inventory_result=...
backfill_inventory_reason=<код>
range_playback_result=...
range_playback_reason=<код>
normalization_cleanup_result=...
normalization_cleanup_reason=<код>
post_deploy_checks_seconds=<целое>    # подготовка + проверка
post_deploy_checks_result=pass|fail
```

Затем выкладка печатает `deploy_result=pass` (нет `fail`) или `deploy_result=pass_with_failed_post_deploy` (код 1).

Если сам оркестратор упал, выводятся все четыре результата `fail` с причиной `check_error`; если не создана запись — три зависимые проверки `fail` с `prepare_failed`; сбой `hold-retry` даёт `retry_state_not_reached` только для `automatic_retry`.

## Закрытый список причин

| Код | Где возможен |
|---|---|
| `prepare_failed` | три проверки на синтетической записи (подготовка не завершилась) |
| `timeout` | любая (ограничение времени) |
| `job_not_ready` | automatic_retry (запись не стала `ready` за срок) |
| `retry_state_not_reached` | automatic_retry (не удалось перевести в «ждёт повтор») |
| `canonical_artifact_count` | automatic_retry, normalization_cleanup (не ровно один файл) |
| `unexpected_status` | range_playback (неожиданный код ответа) |
| `unexpected_headers` | range_playback (заголовки несогласованы) |
| `redirect_refused` | range_playback (получен переход 3xx) |
| `unauthenticated_allowed` | range_playback (без входа отдали содержимое) |
| `attempt_residue` | normalization_cleanup (остались незавершённые попытки) |
| `cleanup_residue` | normalization_cleanup (очистка не дала нулевой остаток) |
| `inventory_gate_violation` | backfill_inventory (любое из четырёх условий ложно) |
| `no_backfill_run_recorded` | backfill_inventory, только `not_applicable` |
| `check_error` | любая (исключение; тип ошибки не печатается) |

## Запрещено в выводе

Идентификаторы пользовательских записей и пользователей, ключи объектов, URL (с параметрами или без), токены, содержимое ответа, тексты ошибок сторонних систем.

## Дополнительные закрытые строки (Q19)

- `post_deploy_prepare_failed_steps=<подшаг>:<код>[,…]` — после неудачной подготовки.
- `post_deploy_failed_steps=<подшаг>:<код>[,…]` — после проверки, если подшаг упал.
- `post_deploy_cleanup_result=warning` — очистка остатка прежнего запуска не удалась.

Подшаг — одно из `budget, artifact, seed, auth, upload, hold, observe, range, snapshot, cleanup`; код — число 0–999. Жёсткий потолок времени проверок при зависании — 111 с (внешние `timeout` 50 + 3 и 55 + 3 с с `--kill-after=3s`). Если внешний `timeout` оборвал `--verify`, все четыре проверки имеют причину `timeout`.
