# Исследование F307

## Что уже есть в коде (проверено чтением)

- `infra/scripts/cd-remote-runtime.sh`: порядок `production_smoke` (автоподача закрыта) → `media_worker_dispatch_open` (принудительное пересоздание `rec-media-worker`) → `api_dispatch_open` → публичная проверка → `final_temporal_readiness` → строки `required_post_deploy` → `finish deployed` → `deployment_complete=1` → `deploy_result=pass`. Откат `rollback_on_exit` срабатывает только пока `deployment_complete != 1`.
- Потребители `deploy_result`: `scripts/ship.py` ждёт ровно `deploy_result=pass` и код 0; `infra/scripts/cd-remote.sh` пропускает любой ненулевой код как есть; `remote-deploy-session.sh` возвращает код удалённого запуска; `scripts/deploy.sh` с `set -e`. Значит `pass_with_failed_post_deploy` + код 1 не публикует выпуск и не ломает остальные обёртки.
- `normalization.pickup.reconcile_normalization_jobs(recover_worker_interrupted=True)` вызывается воркером при старте: задача `retry_wait` с причиной `worker_interrupted` активируется и отправляется в работу сразу (`worker_interrupted_retry` + `activate_due_normalization_retry`), без ожидания 30 с или шага 60 с.
- `record_normalization_failure` (штатная запись сбоя) из состояния `queued` без попыток ставит `retry_wait`, причину, `next_attempt_at = +30 с`, комментирует событие аудита. Требует контекст `worker` того же рабочего пространства.
- Роль `twobrain_rec_media` под контекстом обслуживания `playback_normalization_dispatch` читает `playback_backfill_runs` и `playback_normalization_jobs` по всем рабочим пространствам (политика `*_playback_scheduler_select`). Поэтому снимок для backfill выполняется в `rec-media-worker`, а не под ролью приложения.
- `cleanup_smoke_artifacts.py` уже удаляет `playback_normalization_attempts/jobs` и объекты MinIO синтетического рабочего пространства; `cleanup_smoke_auth_session.py` отзывает сессию.

## Рассмотренные и отвергнутые варианты

| Вариант | Причина отказа |
|---|---|
| Остановить `rec-media-worker` ради сбоя (как F099 T115) | Влияет на общий сервис и пользовательские записи; запрещено решениями F290. |
| Править `next_attempt_at` или вызывать `activate_due_normalization_retry` вручную | Это не «обычный воркер»; проверка ничего бы не доказывала. |
| Дождаться естественного повтора (30 с) и шага reconcile (60 с) без перезапуска воркера | До ~90 с > бюджета 60 с. |
| Новая запись inventory на синтетическом рабочем пространстве | Функция делает commit и создаёт запуск/задачи/аудит; необходимы отдельные права/очистка; оставлено на будущее (спека, Q6). |
| Запускать проверки до записи «выложено» и откатывать при падении | Откат рискованнее самой проверки; решено Q1. |
| Отдельный запуск проверок вне выкладки | Сценарий повтора опирается на перезапуск воркера самой выкладкой; отдельный запуск пришлось бы делать с собственным перезапуском общего воркера. |

## Неопределённости, оставленные открытыми

1. Первый боевой прогон: время ожидания `ready` зависит от состояния очереди других задач (приоритет `new_ingest` выше `due_retry`: при большой очереди пользователей синтетика ждёт). К моменту проверки с перезапуска воркера уже прошла вся выкладка (десятки секунд); потолок ожидания 12 с даёт `fail/timeout`; решение — разбор оператором, не ослабление порога.
2. Тип `Content-Type` воспроизведения: ожидается `audio/mp4`; проверяется префикс `audio/`.
