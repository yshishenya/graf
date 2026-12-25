# Tasks: доступ ИИ-агентов к встречам по MCP (F308)

Пути от `apps/server/`, пакет — `src/twobrain_rec_server/`. Тесты пишутся до реализации.

## Phase 1: Setup

- [X] T001 Добавить `mcp>=2,<3` в `pyproject.toml`, обновить `uv.lock` и пересобрать `constraints.txt` (команда в его заголовке; образ ставит пакеты из него), проверить `import mcp` в собранном образе; настройка `agent_access_enabled` (по умолчанию выключена) в `config.py` и передача `TWOBRAIN_AGENT_ACCESS_ENABLED` в `infra/docker-compose.yml` (Issue #8511)
- [X] T002 Проверить SDK на минимальном примере (подключение к FastAPI, lifespan, Host/Origin, интерфейс провайдера) и записать итог в `specs/308-mcp-server/research.md` (Issue #8512)

## Phase 2: Foundation

- [X] T003 Тесты на PostgreSQL под рабочей ролью в `tests/integration/test_agent_access_rls.py`: поиск секрета по хешу, отзыв из другого пространства и после потери участия, слияние и закрытие учётной записи, очистка и «отозвать все подключения» (Issue #8513)
- [X] T004 Модели и миграция по `data-model.md` в `src/twobrain_rec_server/db/models/agent_access.py` и `db/migrations/versions/0123_agent_access.py`; `USER_IDENTITY_FK_DISPOSITIONS` (Issue #8514)
- [X] T005 Контекст поиска секрета в `src/twobrain_rec_server/db/tenant_context.py` и `db/rls_validation.py` (Issue #8515)
- [X] T006 Отразить миграцию в bootstrap ролей БД и каталоге `local_retention` (как для 0119); если новым операциям обслуживания нужна правка `rec_maintenance_allowed()`, обновить и сверку её тела в bootstrap (Issue #8516)

## Phase 3: US1 — подключить и отозвать (P1)

Проверка: тестовый клиент проходит вход, согласие и отзыв.

- [X] T007 [US1] Контрактные тесты OAuth по `contracts/oauth.md` в `tests/contract/test_agent_access_oauth.py`, включая повтор refresh: до минуты, после минуты, после отзыва, две ветки (Issue #8517)
- [X] T008 [US1] Провайдер OAuth в `src/twobrain_rec_server/agent_access/oauth.py`: только публичные клиенты; проверка схемы адреса возврата и `resource`; произвольный порт для локального адреса; атомарный обмен и окно повтора по `data-model.md` (`load_refresh_token` возвращает использованный секрет внутри окна, поздний повтор отзывает подключение, а не просто отвечает `invalid_grant`) (Issue #8518)
- [X] T009 [US1] Подключить маршруты и выключатель в `src/twobrain_rec_server/agent_access/app.py` и `main.py` (Issue #8519)
- [X] T010 [US1] Экран согласия, список и отзыв в `cabinet/web_routes/agent_access.py` и `cabinet/templates/cabinet/pages/`, ссылка из настроек (Issue #8520)
- [X] T011 [US1] Проверить возврат на `/connect-agent` после каждого способа входа в `tests/integration/test_agent_access_login_return.py` (Issue #8521)
- [X] T012 [US1] Отзыв всех подключений пользователя из `_revoke_other_account_sessions`, `_revoke_other_account_devices` (`cabinet/web_routes/settings.py`), отключения способа входа, `auth/account_closure.py`, `auth/account_merge.py`; тесты проверяют число отозванных строк (Issue #8522)
- [X] T013 [US1] Лимиты и пределы из `contracts/oauth.md` (переиспользовать `auth/rate_limit.py`); операции обслуживания: очистка и «отозвать все подключения» (для отката) (Issue #8523)

## Phase 4: US2 — читать встречи (P1)

Проверка: агент находит встречу и читает итоги и всю расшифровку.

- [X] T014 [US2] Тесты изоляции в `tests/integration/test_agent_access_isolation.py`: матрица из `quickstart.md`; расшаренная встреча читается без права выгрузки; «только итоги» (по гранту, приглашению и рассылке с `published_summary_id`) отдаёт то же, что страница: без новых итогов, говорящих, расшифровки и чужого `summary_id`; подключение после долгого простоя работает (Issue #8524)
- [X] T015 [US2] Отбор доступных встреч и материалов в `src/twobrain_rec_server/agent_access/access.py` (Issue #8525)
- [X] T016 [US2] Тесты контракта инструментов в `tests/contract/test_agent_access_tools.py` (Issue #8526)
- [X] T017 [US2] `graf_status`, `graf_list_meetings`, `graf_get_meeting` в `agent_access/tools.py` (Issue #8527)
- [X] T018 [US2] `graf_get_summary`, `graf_get_transcript` с частями и версией в `agent_access/tools.py` (Issue #8528)
- [X] T019 [US2] Событие `agent_content_delivered` в журнале выгрузок (`connection_id` в `ALLOWED_AUDIT_KEYS`, тип в `POST_EGRESS_REPORT_EVENT_TYPES` и подписи админки), тест отчёта об удалении; лимит вызовов и таймаут 10 секунд с тестом; блокировка `mcp-python-sdk` в `_BLOCKED_INSTRUMENTATION_SCOPES`; тест, что содержимое и запрос не попадают в журналы и спаны (Issue #8529)

## Phase 5: US3 — поиск (P2)

- [X] T020 [US3] Тесты поиска: русские окончания, недоступное не находится, «только итоги» в `tests/integration/test_agent_access_search.py` (Issue #8530)
- [X] T021 [US3] Замер поиска под `twobrain_rec_app` на 1000 встреч; при необходимости функция `SECURITY DEFINER` отдельной миграцией с отдельным ревью (Issue #8531)
- [X] T022 [US3] `graf_search` в `agent_access/tools.py` (Issue #8532)

## Phase 6: Polish

- [X] T023 Инструкции подключения на странице настроек и в справке (Issue #8533)
- [X] T024 Текст об агентах в отчёте об удалении (`deletion/`), в справке и окне «Поделиться» («получатель может читать встречу своим ИИ-агентом, даже без права скачивания») и проверка политики конфиденциальности (Issue #8534)
- [X] T025 Фрагмент `changes/unreleased/`, обновить `docs/current-product-status.md`, записать в `docs/prd-voice-layer-final.md` (раздел 5) отклонение про управление администратором (Issue #8535)
- [ ] T026 Проверка на реальных клиентах по `quickstart.md`, включая два процесса одного клиента; замер списка и поиска на 1000 встреч (Issue #8536)
- [X] T027 Независимое ревью безопасности кода и `$speckit-converge` (Issue #8537)

## Dependencies

T001→T002→T003–T006→US1→US2→US3→Polish. MVP для пилота: Phase 1–4.
