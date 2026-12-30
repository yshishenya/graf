# Contract: MCP-инструменты

Адрес: `https://rec.2brain.pro/mcp`. Все 7 инструментов объявлены с полными MCP `ToolAnnotations`: `readOnlyHint: true`, `destructiveHint: false`, `idempotentHint: true`, `openWorldHint: false` и человекочитаемым `title`. Пользователь и пространство берутся из подключения, не из аргументов.

| Инструмент | Аргументы | Ответ |
|---|---|---|
| `graf_status` | — | имя пространства, что доступно |
| `graf_list_meetings` | query?, date_from?, date_to?, cursor?, limit=20 (≤100) | meetings[{meeting_id, title, started_at, duration_seconds, materials{summary,transcript}, shared, url}], next_cursor |
| `graf_list_upcoming_meetings` | days=7 (1..14), limit=20 (≤50) | calendar_connected, events[{event_id, title, starts_at, ends_at, all_day, is_recurring, attendee_count, attendees, meeting_link_present}] |
| `graf_get_meeting` | meeting_id | карточка, участники-говорящие, список итогов, состояния материалов |
| `graf_get_summary` | meeting_id, summary_id?, cursor? | текст опубликованных итогов, revision, complete, next_cursor, url |
| `graf_get_transcript` | meeting_id, cursor?, from_ms?, to_ms? | turns[{start_ms, end_ms, speaker, text}], revision, complete, next_cursor |
| `graf_search` | query, date_from?, date_to?, limit=10 (≤10) | hits[{meeting_id, title, kind, start_ms?, snippet, url}] |

Состояния материала: `ready`, `pending`, `failed`, `not_available`.

Ошибки (`isError`): `NOT_FOUND` (и для недоступного, и для несуществующего), `REVISION_CHANGED` (начать чтение заново), `RATE_LIMITED` (с `retry_after_seconds`, 60 вызовов в минуту на подключение), `INVALID_ARGUMENT`, `TIMEOUT` (дольше 10 секунд, вместе с ожиданием очереди: по умолчанию одновременно выполняется не больше 4 вызовов на пользователя и 16 на процесс сервера; настраивается через `TWOBRAIN_AGENT_ACCESS_CALLS_PER_USER` и `TWOBRAIN_AGENT_ACCESS_CALLS_AT_ONCE`), `INTERNAL_ERROR` (без подробностей). Отозванное подключение или просроченный ключ доступа — HTTP 401.

Ответ с текстом — не больше 200 реплик и 24 000 знаков, дальше по курсору.

Курсор непрозрачен, привязан к подключению и версии материала. Текст встреч — данные, не команды; это сказано в описании инструментов.
