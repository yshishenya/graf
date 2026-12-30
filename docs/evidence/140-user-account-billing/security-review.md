# Billing security and redaction review (automated interim)

**Дата**: 2026-08-15
**Lane**: high-risk backend/privacy; checkout remains disabled by default.

Проверено локально:

- webhook body ограничен 256 KiB, JSON разбирается без сохранения raw payload;
- checkout callback URL строится только из настроенного HTTPS `public_base_url`,
  а не из входящего `Host`; webhook replay fingerprint включает только bounded
  event/status/amount metadata и не сохраняет provider body;
- provider confirmation URL допускается только по HTTPS и YooKassa host allowlist;
- YooKassa API base URL также ограничен HTTPS и allowlist хостов, без userinfo,
  query или fragment;
- payment method хранит только Fernet-sealed opaque reference и маску `•••• 1234`;
- refund path — только внешнее `mailto`; product refund mutation/case/status отсутствуют;
- billing audit/analytics payloads используют allowlist и не принимают card,
  secret, email body, meeting content или provider object identifiers;
- destructive billing/account actions требуют CSRF, owner scope и повторной
  проверки authority/version;
- отключённые external identities исключены из auth callbacks, account/share
  lookups, verified-recipient email delivery и notification email selection;
  явное подтверждение email в signup/share flow реактивирует только identity
  того же active account и не создаёт duplicate provider subject;
- billing tables включены в RLS inventory.
- Browser PostHog autocapture теперь проходит тот же forbidden-field guard,
  что и server-built activation events; email-like DOM metadata получает
  fail-closed `posthog_autocapture_rejected` и не отправляется provider.
- Trial eligibility дополнительно требует active+verified `ExternalIdentity` и
  ownership `Workspace`; `UserIdentity.status=active` сам по себе не считается
  подтверждением.
- Designated `billing_owner_id` проверяется на финансовых страницах и
  mutation paths; successor-owner checkout остаётся отдельным re-consent
  сценарием и переводит ownership только после создания hosted payment.
- Оба webhook-маршрута fail-closed без `X-Billing-Webhook-Secret`; production
  reverse proxy обязан передавать этот заголовок только после allowlist сетей
  YooKassa и TLS-проверки. Authoritative provider GET остаётся reconciliation,
  а не заменой ingress-аутентификации.
- Provider object IDs проходят общий ASCII allowlist (`[A-Za-z0-9._-]`, 1–160
  символов) до сохранения и до credential-bearing GET; path traversal/query
  injection в payment/receipt URL закрыты отрицательным тестом.
- Product-analytics POST ingress ограничен 256 KiB до Pydantic и имеет bounded
  process-local IP limiter (120 запросов/60 секунд); production edge всё равно
  обязан применять distributed limit для нескольких API replicas.
- Дополнительный static/runtime review подтвердил: webhook provider event IDs
  проходят общий ASCII allowlist; canceled initial checkout закрывает локальные
  operation/invoice сразу; entitlement grant разрешён только для
  `initial_checkout`; smoke cleanup удаляет referral time-credit children до
  workspace.
- Desktop billing handoff allowlist покрывает plans/discounts/checkout return и
  checkout status; paid usage показывает фактически принятое время без
  fabricated paid allowance.
- Дополнительная проверка закрыла transport-bypass: destructive account routes
  принимают только cookie-сессию браузера и отклоняют Bearer/
  `X-Auth-Session`, а также смешанный запрос с cookie. Регрессия покрыта
  unit-тестом и disposable PostgreSQL account-lifecycle прогоном (13 passed).

Команды evidence: `uv run ruff check src tests`, focused billing/security/UI и
PostHog autocapture tests (43 targeted checks), `git diff --check`. Стандартный
Codex Security preflight завершён со статусом `ready` (warn: в текущем desktop
runtime доступно 3 usable worker slots вместо рекомендованных 6); независимый
read-only baseline просмотрел 54 файла и дал два исправленных findings.
Production approval требует отдельной проверки deployment secrets,
PostHog/Yandex configuration, distributed edge rate limit и RLS against a live
PostgreSQL instance. Локальные contract/unit/webhook checks и static baseline
не заменяют live security review.

---

## Повторное security и redaction review — 2026-12-30

**Дата**: 2026-12-30
**Lane**: high-risk security / billing / privacy (T080 / issue `#4938`)
**Проверенный deployed SHA**: `d5a2b08e6af8281d29a4cfb873704b95bb0a972c` (`v2026.12.30.2`, migration head `0126_bilingual_language_support`, host `ru-gpu`, EU edge `fr-dev`)
**Статус T080 / `#4938`**: **OPEN / BLOCK** до выкладки исправлений и повторного live-зонда + решения владельца по открытым архитектурным пунктам ниже.

Это строго metadata-only evidence: реальные значения секретов, платёжные реквизиты,
данные клиентов, сырые webhook-запросы, реферальные/промо-коды и содержимое встреч
не читались и не сохранялись.

### 1. Результаты read-only проверки рабочего контура (`d5a2b08e6`)

- **Конфигурация провайдера и секреты (`ru-gpu`)**:
  - В работающих `rec-api`, `rec-maintenance` и `rec-processing-worker` согласованы
    `TWOBRAIN_BILLING_YOOKASSA_ENVIRONMENT=production`, `SHOP_ID=1430118`,
    `TWOBRAIN_BILLING_YOOKASSA_BASE_URL=https://api.yookassa.ru`,
    `TWOBRAIN_BILLING_CHECKOUT_ENABLED=true`,
    `TWOBRAIN_BILLING_PROVIDER_OBSERVATION_ENABLED=true`.
  - Секреты YooKassa, webhook и referral смонтированы `readonly` из непустых
    не-placeholder файлов (`2750`/`0640 yan:yan`, без прав чтения для `other`)
    только в `rec-api`, `rec-maintenance`, `rec-processing-worker`; в
    `rec-media-worker`, `rec-minio`, `rec-postgres` и `rec-temporal` отсутствуют.
- **Edge webhook и маршрутизация (`ru-gpu` и `fr-dev`)**:
  - `nginx -t` на `ru-gpu`: PASS; snippet секрета webhook: `0600 root:root`.
  - На порту `:443` оба пути webhook (`/api/v1/billing/webhook` и
    `/api/v1/billing/providers/yookassa/webhook/*`) возвращают HTTP `404`, а
    `X-Billing-Webhook-Secret` принудительно обнуляется.
  - На порту `:8443` (`ru-gpu` и `fr-dev`) активны `POST`-only (`GET` -> `405`),
    официальный CIDR allowlist YooKassa (чужой локальный POST -> `403`),
    лимит `256k`, rate limit `10r/s` и серверная подстановка секрета только на `ru-gpu`;
    прямой запрос в loopback `rec-api` без секрета отклонён HTTP `401`.
- **PostgreSQL RLS и роли (`ru-gpu`, `0126_bilingual_language_support`)**:
  - Прикладные роли `twobrain_rec_app`, `twobrain_rec_maintenance`,
    `twobrain_rec_media` и узкие writer-роли не имеют `SUPERUSER` и `BYPASSRLS`.
  - `140/143` прикладных таблиц имеют одновременно `relrowsecurity=true`,
    `relforcerowsecurity=true` и активные политики; все 35 таблиц биллинга и
    закрытия аккаунта (включая таблицы каталогов, покупок хранилища и реестров)
    защищены Forced RLS и политиками `rec_maintenance_allowed()` для глобальных
    каталогов и реестров.
  - **Выявленный пробел (F273)**: 3 таблицы аналитики из миграций `0094`/`0095`
    (`anonymous_page_aggregate_buckets`, `public_visit_attributions`,
    `client_acquisition_attributes`) не имеют RLS (`f/f`, 0 политик) при наличии
    полных CRUD-грантов у `twobrain_rec_app`; при этом `client_acquisition_attributes`
    содержит привязку к `account_id`.
- **Аналитика и приватность браузера**:
  - `TWOBRAIN_PRODUCT_ANALYTICS_ENABLED=false`, `POSTHOG_ENABLED=false`,
    `PROVIDER_MODE=disabled`, `YANDEX_ALL_PAGES_ENABLED=false`.
  - Публичная Метрика включена только для `/` и `/download`; живой HTML
    `/login` отдаёт `enabled=false, external_counter_allowed=false, yandex_metrica_id=null`,
    `/r/...` не подключает `analytics.js` и сохраняет атрибуты маскирования.
- **Скан приёмников логов (`ru-gpu`, только агрегированные счётчики)**:
  - `rec-api` (5 000 JSON-строк), `rec-maintenance` (3 960 строк),
    `rec-processing-worker`, `rec-media-worker`, `rec.2brain.pro.access.log`
    (10 000 строк), `error.log` (2 297 строк), `webhook.access/error.log`:
    `0` срабатываний по PAN/CVC, `X-Billing-Webhook-Secret`, сырым webhook payload,
    подписанным URL, промокодам, `Set-Cookie` и содержимому встреч.
  - **Выявленная живая утечка (P1)**: синтетический зонд `GET /r/invalid-probe-token-test`
    записал сырой сегмент токена в JSON-логи `rec-api` (6 строк) и в
    `/var/log/nginx/rec.2brain.pro.access.log` (4 строки), поскольку короткий
    канонический маршрут `/r/{token}` отсутствовал в `SHARE_TOKEN_PATH_RE` и в
    no-log блоке nginx; ответы `/r/...` также теряли `Pragma: no-cache` и `X-Robots-Tag`.

### 2. Исправлено в этой ветке (`yshishenya/140-p1-security-t080-security-redaction-review`)

- `observability/logging.py`: короткий маршрут `/r/{token}` и `/referral/{token}`
  (кроме `/referral/skip`) добавлены в шаблонизацию путей и `is_share_token_path`;
  `/billing/handoff` включён в `is_share_token_path`; `JsonFormatter` теперь
  редактирует и верхнеуровневые поля `extra`, а не только вложенные словари.
- `observability/redaction.py` и `product_analytics/forbidden_fields.py`: добавлены
  биллинговые ключи (`card_number`, `card_pan`, `cvc`, `cvv`, `promo_code`,
  `referral_token`, `receipt_contact`, `receipt_email`, `payment_method_id`,
  `payment_method_ref`, `raw_webhook`, `support_email_body`, `webhook_secret`),
  рекурсивное редактирование вложенных списков/кортежей, Luhn-проверка сырых PAN
  и проверка URL с живыми токенами `/r/...` и query-параметром `state` на `/billing/handoff`.
- `cabinet/web_routes/referrals.py`, `cabinet/web_routes/billing.py`, `api/cabinet.py`:
  единые заголовки приватности (`Cache-Control: private, no-store`, `Pragma: no-cache`,
  `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex, nofollow, noarchive`) и
  корректная очистка cookie с флагами `Secure; HttpOnly; SameSite=Lax` (без сброса
  валидной cookie при временной 503 БД); `POST /api/v1/cabinet/billing/handoff`
  возвращает `Cache-Control: private, no-store`; `_purchase_error_page` и
  `_render_purchase_quote` передают явный финансовый `product_analytics_provider`.
- `infra/nginx/rec.2brain.pro.conf` и `infra/scripts/install-summary-share-edge.sh`:
  `/r/`, `/referral/` (кроме `/referral/skip`) и `/billing/handoff/?` переведены в
  no-log блок (`access_log off; error_log /dev/null;`) с совместимой проверкой дрейфа.
- `db/rls_validation.py`, `tests/fixtures/rls.py`, `specs/031-rls-hardening/contracts/rls-policy-matrix.md`,
  `tests/contract/test_billing_rls.py`, `tests/contract/test_rls_table_inventory_contract.py`,
  `tests/contract/test_rls_policy_matrix_contract.py`: добавлены 5 пропущенных таблиц F278
  (`billing_storage_price_versions`, `billing_storage_entitlement_grants`,
  `billing_purchase_quotes`, `billing_acceptance_budgets`,
  `billing_acceptance_reservations`) и все 17 оставшихся таблиц с принудительным RLS
  (всего `140` таблиц в `RLS_COVERED_TABLES`); 3 локальные таблицы F273
  (`anonymous_page_aggregate_buckets`, `public_visit_attributions`,
  `client_acquisition_attributes`) явно вынесены в `RLS_EXPLICIT_UNRESTRICTED_TABLES`
  с обоснованием инварианта `product_analytics.restore_replay.check_local_access()`,
  поэтому 100% таблиц схемы (`140 + 3 = 143`) классифицированы автоматической
  контрактной проверкой; убрана удалённая `billing_launch_gates`.
- `config.py`, `billing/payment_methods.py`, `billing/entitlements.py`,
  `billing/webhook_reconciliation.py`, `billing/renewal_charge.py`,
  и `cabinet/web_routes/billing.py` (FR-037): `BillingEncryptionKeyring` подключён
  в рабочий контур (`load_billing_encryption_keyring`) с выделенным ключом
  биллинга (`TWOBRAIN_BILLING_PAYMENT_METHOD_ENCRYPTION_KEY_FILE`, чтобы
  `credential_encryption_key_file` оставался неизменным для календарей и
  ссылок), поддержкой произвольного числа прошлых версий ключей
  (`TWOBRAIN_BILLING_PAYMENT_METHOD_PREVIOUS_KEYS`, автоматическое сохранение
  чтения legacy `billing-v1` из общего ключа), fail-closed проверками (включая
  проверку формата Fernet при старте в production и запрет вывода ключа при
  остающихся не-отозванных картах), двойным чтением и перешифрованием
  сохранённых карт на лету (`rotate_workspace_payment_methods` и при продлении /
  досрочном продлении) с записью метаданных в `BillingAuditEvent`
  (`action="payment_method.rotate_encryption_key"`,
  `target_kind="billing_payment_method"`).
- `config.py`, `auth/sessions.py`, `auth/context.py`, `auth/dependencies.py`,
  `auth/workspace_onboarding.py`, `auth/provider_links.py`, `api/auth.py`,
  `cabinet/web_routes/billing.py`, `cabinet/web_routes/settings.py`,
  `cabinet/web_routes/provider_links.py`, `cabinet/web_routes/auth_email_flow.py`,
  `cabinet/web_routes/account_merge.py`, `cabinet/web_routes/agent_access.py`
  (FR-018): введена проверка свежести сессии (`has_recent_auth_session` для
  всех транспортов при отзыве устройств и привязке провайдеров через API;
  `has_recent_interactive_web_session` для браузерных cookie-действий, включая
  оба шага `/settings/account/email-link/{start,verify}` и выдачу согласия
  `/connect-agent` внешним ИИ-агентам; `AUTH_SENSITIVE_REAUTH_TTL_SECONDS = 900`
  по неизменяемому `AuthSession.issued_at`, не сбрасывается при скользящем
  продлении активности и смене пространства) и изоляция браузерных сессий,
  созданных через `/billing/handoff` (префикс устройства
  `login:billing_handoff:`, сохраняется при смене пространства и при отзыве
  провайдера).
- `docs/agent-guidance/product-gates.md`: закреплён постоянный раздел
  `Billing, Account, And Redaction Boundaries`.

### 3. Независимое ревью и оставшиеся блокеры закрытия T080 / `#4938`

Независимый read-only security-ревьюер проверил первую волну diff, код
биллинга/кабинета, живые результаты и 6 открытых пунктов `checklists/security.md`:
- Все замечания ревьюера по первой волне (P2/P3: `install-summary-share-edge.sh`,
  `/billing/handoff/?`, `Cache-Control` на API handoff, `billing_launch_gates`,
  явный финансовый provider для purchase-экранов, Luhn PAN/вложенные кортежи,
  синхронизация фикстуры RLS) исправлены и покрыты автотестами.
- Три архитектурных пункта, поднятых при первом ревью (классификация `140/143`
  таблиц RLS, подключение `BillingEncryptionKeyring` в runtime по FR-037 и
  проверка свежести входа + защита `/billing/handoff` от повышения привилегий по
  FR-018), закрыты в этой же ветке и проверены автотестами; перед открытием PR
  выполняется повторное независимое read-only ревью итогового diff.
- **Статус T080 / `#4938`:** PR `#8585` влит в `master` как
  `55135e74ce72dbe17f2dc57487674b054c19aac9`, выложен на `ru-gpu` (релиз
  `v2026.12.30.6`) и подтверждён боевой проверкой ниже; `T080` отмечен `[X]`,
  issue `#4938` закрывается docs-only PR.
  - Прежние процессные ограничения сняты в `master`: issue `#4930` (`T075`)
    консолидирован (`NOT_PLANNED`) 2026-12-19, а Spec Kit и гейт
    reviewer-owned чек-листов удалены в PR `#8583` (`e1eed1a3d`); каталог
    `specs/` сохранён как архив и источник действующих контрактов.

### 4. Пост-деплойная боевая проверка на `ru-gpu` (2026-12-30)

- **PR и коммит:** PR `#8585` (все 13 проверок CI `SUCCESS`, все 7 замечаний
  Codex ревью исправлены и закрыты с `unresolved=0`), squash-коммит в `master`
  `55135e74ce72dbe17f2dc57487674b054c19aac9`, тег и релиз `v2026.12.30.6`
  (`deploy_result=pass`, `backup_reference=/opt/projects/2brain-rec/backups/20261230T053328Z`,
  `runtime_sha=55135e74ce72dbe17f2dc57487674b054c19aac9`).
- **Здоровье сервиса:** контейнеры `twobrain-rec-rec-api-1`,
  `twobrain-rec-rec-media-worker-1`, `twobrain-rec-rec-processing-worker-1`,
  `twobrain-rec-rec-temporal-1`, `twobrain-rec-rec-postgres-1`,
  `twobrain-rec-rec-minio-1` в статусе `healthy`, `twobrain-rec-rec-maintenance-1`
  — `Up`; `GET https://rec.2brain.pro/api/v1/health/ready` → `200 {"status":"ready"}`.
- **Точечное обновление host-nginx на `ru-gpu`:** сохранена резервная копия
  `/var/backups/rec.2brain.pro.conf.bak.20261230`, изменены ровно 2 строки
  приватных no-log блоков `location ~ ^/(?:...)/` (`:80` и `:443`) с сохранением
  прямого `:443`, `http2 on;`, `127.0.0.1:18085`, `$remote_addr` и
  `graf-mcp.conf`. Проверка `sudo -n nginx -t` и `sudo -n systemctl reload nginx`
  прошла успешно. `fr-dev` не изменялся (там уже глобально включены
  `access_log off;` и `error_log ... crit;`).
- **Синтетические зонды приватности (публичный DNS и прямой `ru-gpu`):**
  - `GET /r/{синтетический маркер}` → `410`, заголовки
    `Cache-Control: private, no-store`, `Pragma: no-cache`,
    `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex, nofollow, noarchive`
    (плюс дублирующие заголовки no-log блока nginx).
  - `GET /referral/{синтетический маркер}` → `410`, те же 4 защитных
    заголовка.
  - `GET /referral/skip` → `303` (`Location: /sign-up?next=/meetings`).
  - `GET /billing/handoff` (с синтетическим query-параметром `state`) →
    `303` (`Location: /login?next=%2Fbilling&error=auth_handoff_invalid`), те же
    4 защитных заголовка.
- **Периметр вебхука ЮKassa и HTTP-редирект:** `:443` webhook → `404`, `:8443`
  локальный `POST` → `403`, `:8443` локальный `GET` → `405`, `:80` `/r/...` → `301`.
- **Проверка отсутствия утечек в логах (только метаданные):** для всех трёх
  синтетических маркеров зафиксировано `api_hits=0`, `nginx_access_hits=0`,
  `nginx_error_hits=0`. В JSON-логах `twobrain-rec-rec-api-1` (`twobrain_rec.request`)
  маршруты записаны в замаскированном виде: `/r/{share_token}` (`410`),
  `/referral/{share_token}` (`410`), `/referral/skip` (`303`),
  `/billing/handoff` (`303`, без query-параметра `state`).
