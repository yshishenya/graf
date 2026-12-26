# Data model (F308)

| Таблица | Поля | Правила |
|---|---|---|
| `agent_oauth_clients` | client_id (`TEXT`, 1..2000), client_kind (`'dcr'` / `'cimd'`), verified_host?, metadata_expires_at?, client_name (очищенное), redirect_uris, created_at | Только публичные клиенты, секрета нет. Вне пространств (миграция `0125_agent_access_cimd`) |
| `agent_authorization_requests` | id, client_id (`TEXT`, 1..2000), redirect_uri, redirect_uri_provided_explicitly, state, code_challenge, resource, scopes, expires_at (10 мин), consumed_at | Гасится атомарно: двойное «Разрешить» не создаёт второе подключение |
| `agent_connections` | id, organization_id, workspace_id, user_id, client_id (`TEXT`, 1..2000), client_name, verified_host?, created_at, last_used_at, revoked_at, revoke_reason | Срока нет. Пользователь читает и отзывает свои во всех пространствах |
| `agent_secrets` | token_hash (PK), parent_hash?, kind: code/access/refresh, connection_id, client_id (`TEXT`, 1..2000), organization_id, workspace_id, user_id, scopes, resource, expires_at?, used_at, redirect_uri?, redirect_uri_provided_explicitly?, code_challenge? | code — 60 с; access — 1 ч, программа обновляет его сама; refresh — без срока, сменяется при каждом обмене |

Переходы подключения: создано → действует → отозвано (окончательно).

Когда участие в пространстве перестаёт быть действующим или удаляется, триггер базы на `workspace_memberships` отзывает подключения участника к этому пространству (`membership_ended`), чтобы восстановление участия их не оживило. При объединении учётных записей отзываются подключения обеих.

- Обмен кода и refresh атомарен: `UPDATE … SET used_at WHERE used_at IS NULL RETURNING`. Повтор кода отзывает подключение (окна у кода нет). Повтор refresh в течение 60 секунд от первого обмена (окно не продлевается) выдаёт новую пару, позже — отзывает подключение. У секрета хранится `parent_hash`: если обменивают refresh, а другой с тем же родителем уже обменян, подключение отзывается. Отозванное подключение окно не оживляет.
- `/revoke` любого секрета отзывает всё подключение.
- Очистка просроченных запросов и клиентов без подключений (30 дней) — операция обслуживания `agent_access_maintenance`: под обычным RLS она не видит чужие подключения. Устанавливается по расписанию через `infra/scripts/install-agent-access-cleanup-timer.sh`.
- Политика `agent_oauth_clients_cimd_refresh` разрешает `UPDATE` в `agent_oauth_clients` строго для `client_kind = 'cimd'` по точному `client_id` из контекста поиска; строки `dcr` остаются неизменяемыми.

## RLS

- `agent_connections`, `agent_secrets`: доступ по `user_id` текущего пользователя во всех пространствах; отдельные политики для `account_merge` (обе учётные записи), закрытия и обслуживания.
- `agent_oauth_clients`, `agent_authorization_requests`: до входа — только строка по известному идентификатору.
- Новые внешние ключи на пользователя вносятся в `USER_IDENTITY_FK_DISPOSITIONS` как `revoked`.

Поиск секрета происходит до того, как известен пользователь: нужен контекст `AgentAccessLookupContext(lookup_key)` по образцу `AuthSessionLookupContext`: видна только строка с этим хешем секрета, `client_id` или номером запроса. Секрет этот контекст только читает.

Индексы поиска: не создаются до замера (см. plan.md, поиск).
