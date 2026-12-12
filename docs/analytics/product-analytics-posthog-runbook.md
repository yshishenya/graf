# Product Analytics PostHog Runbook

Feature: `096-product-analytics-provider-rollout`

Status: `production_runtime_live_safe_validated_with_hardening_followups`

This runbook is safe to commit. It contains no live PostHog project key,
provider secret, token, cookie, visitor identifier, raw event payload, screenshot,
meeting content, transcript, audio, signed URL, or private local path.

## Purpose

Self-hosted PostHog is the primary GRAF product analytics workspace for feature
096. It is first-party and owner-controlled, so it may receive broad product
analytics and browser autocapture. That wider PostHog scope does not apply to
Yandex, paid advertising surfaces, committed evidence, logs, screenshots, or raw
payload dumps.

PostHog Cloud is out of scope for this rollout.

## Hosting Decision

- First placement: same production server as GRAF.
- Public route: separate analytics domain, `analytics.2brain.pro`.
- Runtime boundary: separate Docker Compose project from the GRAF app stack.
- Portability: must be movable later to a separate analytics server without
  changing event names, identity rules, dashboard definitions, or disclosure
  copy.

## DNS And TLS

Domain: `analytics.2brain.pro`.

Production runtime metadata recorded on 2026-07-09:

- internal analytics `_health` check returned `ok`;
- external HTTPS analytics `_health` check returned `ok`;
- the GRAF app health check stayed `ready` after runtime provider enablement.

DNS evidence may record only:

- domain label;
- record type;
- status: pending/pass/blocked;
- non-secret blocker code.

TLS evidence may record only:

- certificate issuance status;
- renewal status;
- route status;
- non-secret blocker code.

Do not commit provider screenshots, account details, private IP inventories, or
secret material as DNS/TLS evidence.

## Compose And Deploy Handoff

The production PostHog runtime comes from the official PostHog self-hosted
Docker Compose deployment generated on the target server for a reviewed
DockerHub image tag or commit. The committed
`infra/posthog/docker-compose.posthog.yml` file is the GRAF handoff/preflight
contract for secret, resource, backup, rollback, and evidence expectations. It
is not the complete upstream PostHog runtime stack.

`infra/scripts/cd-remote.sh --dry-run` must report the separate PostHog handoff
as metadata only:

```text
posthog_stack_handoff=dry_run_metadata_only
posthog_stack_contract=infra/posthog/docker-compose.posthog.yml
posthog_stack_runtime_source=official_posthog_hobby_generated_compose_required
posthog_stack_execute=requires_explicit_release_approval
```

The dry-run handoff is not production execution. Starting or updating the
PostHog stack in production requires separate explicit release approval.

The official runtime normally includes more than web, worker, Postgres, and
Redis. The release operator must preserve the upstream-required services such
as ingestion/capture workers, ClickHouse, Kafka-compatible broker, object
storage, proxy/TLS, and any additional services required by the reviewed
PostHog release. Do not deploy a simplified GRAF-only Compose file as if it were
the full PostHog stack.

Runtime fix recorded on 2026-07-09:

- the generated node services needed explicit internal Redis settings for
  logs/traces and the combined plugins service;
- `LOGS_REDIS_HOST`, `LOGS_REDIS_PORT`, `LOGS_REDIS_TLS=false`,
  `TRACES_REDIS_HOST`, `TRACES_REDIS_PORT`, and `TRACES_REDIS_TLS=false` must
  be present where the generated runtime starts logs/traces consumers;
- without these values, the services can try localhost or Redis TLS and exit
  even while the main web health check is green.

## Required Runtime Boundaries

PostHog must stay separate from the GRAF application stack in these areas:

- domain and TLS route;
- Compose project name;
- services and networks;
- runtime secret files;
- volumes and backup targets;
- resource limits;
- log retention;
- health checks;
- RBAC/access review;
- dashboard/export permissions;
- rollback switches.

## Secret Handling

Live values are never committed. Runtime secrets are supplied through secret
files or equivalent out-of-git mounts.

Required logical secrets:

| Logical Secret | Runtime Target | Evidence Allowed |
| --- | --- | --- |
| `POSTHOG_PROJECT_KEY` | `rec-api`, browser/direct config where required | present/redacted status only |
| `POSTHOG_SECRET_KEY` | PostHog stack | present/redacted status only |
| `POSTHOG_DB_PASSWORD` | PostHog database | present/redacted status only |
| `POSTHOG_REDIS_PASSWORD` | Redis if enabled | present/redacted status only |
| `POSTHOG_OBJECT_STORAGE_SECRET` | object/blob storage if enabled | present/redacted status only |

Runtime note for non-swarm Docker Compose: `uid`, `gid`, and `mode` on Compose
secrets may be ignored and host files may be bind-mounted as-is. If `rec-api`
fails closed on an unreadable provider secret, correct only the runtime file
permissions/ownership outside git and rerun health plus provider smoke. Do not
print the secret value.

Forbidden evidence:

- key values;
- secret file contents;
- raw request/response payloads;
- screenshots with account or visitor data;
- event/autocapture/replay exports.

## Invitation SMTP Through Postal

GRAF already sends transactional mail through the owner-controlled Postal
installation. PostHog invitation mail follows the same contour, but uses SMTP
because PostHog owns the email task: configure its dynamic instance settings
to use the internal `postal-smtp:25` service, a dedicated Postal SMTP
credential, and a sender in the Postal-owned `tutor.2brain.pro` domain. Do not
reuse the GRAF Postal HTTP API key as an SMTP password, and do not use a sender
domain that Postal does not own.

The current production hop is inside the private Docker network, so
`EMAIL_USE_TLS=false` and `EMAIL_USE_SSL=false` are intentional. This does not
make the public Postal SMTP endpoint an unauthenticated relay. Keep the
credential only in PostHog's instance settings database and never print it or
commit it. After changing settings, restart the PostHog worker so its cached
email configuration is refreshed, then resend the existing invitation rather
than creating another one.

Verify all of the following without recording recipient data or message
content:

- PostHog reports email available and its web/worker health endpoints return
  HTTP `200`;
- the worker records a sent timestamp for the invitation message;
- Postal logs show accepted SMTP authentication, sender/recipient acceptance,
  and `250` message-data acceptance.

The production Postal Compose handoff now declares `graf-posthog_default` as
an external shared network and attaches `postal-smtp` to it alongside the
Postal network. After a Postal update or recreation, rerun the Compose config
check and verify that PostHog resolves `postal-smtp:25` before relying on
invitation delivery. If the worker cannot connect, keep product analytics
fail-closed; this mail path must never block normal GRAF workflows.

## Image Pinning

Committed Compose files must not default to the mutable `latest` PostHog image.
Generated runtime images must be pinned to explicitly reviewed release tags or
image digests outside git and recorded only as redacted/pinned-status evidence.

The operator may use an out-of-git env file for the GRAF handoff contract:

```sh
POSTHOG_RUNTIME_ENV_FILE=/opt/graf/posthog/posthog.production.env \
POSTHOG_IMAGE=posthog/posthog:<reviewed-release-tag> \
docker compose -f infra/posthog/docker-compose.posthog.yml config
```

This command validates the GRAF handoff contract only. Live PostHog startup
still requires the official generated PostHog Compose runtime and explicit
release approval.

Runtime hardening recorded on 2026-07-09: generated runtime references that
previously used mutable `latest`/`master` tags were pinned by digest in the
out-of-git production runtime, Compose config validation passed, the analytics
domain returned `_health=ok` after restart, and post-pinning web/desktop
live-safe smoke events were ingested. Keep this pinning check in every future
PostHog stack update.

For the GRAF app stack, the base Compose file mounts optional PostHog/Yandex
provider secret slots from `infra/secret-placeholders/disabled_optional_provider_secret`
while product analytics is disabled. That placeholder is intentionally empty:
it lets Docker start without live provider files, and the app treats it as
missing if someone points a runtime `*_FILE` setting at it. When enabling
PostHog delivery, set the host-side `TWOBRAIN_PRODUCT_ANALYTICS_POSTHOG_PROJECT_KEY_SECRET_FILE`
to an out-of-git `infra/secrets/...` file and keep
`TWOBRAIN_PRODUCT_ANALYTICS_POSTHOG_PROJECT_KEY_FILE=/run/secrets/graf_posthog_project_key`.

## Data Scope

Allowed inside self-hosted PostHog:

- approved 094 activation events;
- approved public acquisition events from 093;
- server-mediated product events;
- web-direct page/event/autocapture data;
- desktop-direct product analytics data;
- broad browser autocapture for current browser-rendered GRAF pages;
- future browser page autocapture after global credential suppression exists;
- product-visible identity/context that GRAF can already display to authorized
  operators, such as role/category labels and owner-controlled user/account
  context, when retained inside the self-hosted PostHog workspace only.

Forbidden everywhere, including first-party PostHog:

- passwords and passcodes;
- OAuth codes;
- access, refresh, and ID tokens;
- API keys;
- provider/client secrets;
- signed URLs;
- cookies;
- private keys;
- raw audio files;
- raw transcript/meeting-content dumps;
- raw payload dumps in logs or evidence.

## Autocapture

096 enables PostHog autocapture for every current browser-rendered page class.
The page inventory records sensitivity, expected product-visible data,
credential suppression, retention/deletion truth, owner role, dashboard purpose,
and rollback behavior.

Autocapture is not session replay.

Rendered-page wiring is validated, not only helper-level configuration:

- public pages such as `/`, `/download`, and `/privacy` render anonymous
  first-party PostHog provider config;
- auth pages such as `/login` and `/sign-up` render anonymous first-party
  PostHog provider config;
- authenticated cabinet, settings, calendar, meeting detail, deletion report,
  and embedded desktop webview pages render pseudonymous `graf_pseudo_*`
  `distinct_id` values;
- the browser sends autocapture through the first-party
  `/api/v1/product-analytics/posthog-web-capture` proxy;
- provider smoke rejects credential material such as token-like actions before
  returning dry-run success.

## Session Replay

Default state: disabled.

Replay may be enabled later only after page-class proof covers:

- masking by default;
- URL/title/referrer sanitization;
- form/input suppression;
- private DOM hiding;
- storage and retention;
- QA evidence;
- legal approval;
- dashboard caveat;
- rollback.

## Initial Same-Server Resource Thresholds

These are the concrete first-pass limits for the same-server deployment. The
thresholds are review and rollback contracts; they do not claim that an alerting
service exists. A future monitor must emit only the status, threshold and
blocker code described here.

| Area | Initial Threshold | Rollback/Review Trigger |
| --- | --- | --- |
| CPU | Per-service Compose caps: `worker=4`, `web=3`, `clickhouse=3`, `elasticsearch=2`, `db=2`, `kafka=2`, `plugins=2`, `temporal-django-worker=2`; all other services are capped at `0.5–1` CPU. | Review at host 1-minute load `>=9` for 5 minutes; the guard alerts on a sample at `>=11`. |
| Memory | Per-service Compose caps: `worker=12g`, `web/clickhouse/elasticsearch=8g`, `db/kafka/plugins/temporal-django-worker=4g`, `zookeeper/temporal/ingestion/object-storage/recording-api=2g`, small services `1g`. | Roll back on any PostHog `OOMKilled=true`, more than 2 new restarts in 10 minutes, or host available memory `<16 GiB`. |
| Disk | Keep analytics volumes separate; review below `20%` free and block/rollback before `<10%` free on the configured analytics filesystem. | Mark PostHog not ready, disable provider delivery, preserve GRAF workflows, and restore only after backup and free-space checks pass. |
| Network | Analytics traffic remains on `analytics.2brain.pro`; probe analytics health every 60 seconds. | The guard alerts after 2 consecutive failed analytics/GRAF probes; latency and 3-of-5 probe review remain operator checks. |
| Logs | `json-file` rotation `max-size=50m`, `max-file=3` for every generated-stack service. | Review if rotation is missing or forbidden fields appear; stop provider delivery before unbounded growth can affect GRAF. |
| Backups | Daily full local backup, metadata-only evidence; target 0 ≤ completed-set age <26h; last 7 successful complete sets, minimum 2; consistent isolated restore within 30 days. Local-only owner decision 2026-10-22; T117 local candidate; installation and T118 pending. | Block readiness if backup is missing/stale or restore rehearsal fails; use the last known-good compose/volume state. |
| Retention (historical 2026-07 receipt, superseded target) | The receipt observed product event retention of `84` months; the historical self-hosted session-recording policy was `90d` while recording is opted out; the session-replay bucket has an enabled 90-day object-lifecycle rule. | Review any policy/category without a documented owner and deletion behavior; do not claim lifecycle readiness from an empty table alone. The 90-day project value is a reversible self-hosted database override because the supported API rejected the entitlement. |

The 2026-07-20 production receipt verified the 35-service Compose configuration,
35 CPU entries, 35 memory entries, 33 running containers with non-zero runtime
CPU/memory limits, zero OOM-killed containers, analytics health `200`, GRAF
readiness `200`, and `29%` disk used. The production compose change is kept
outside git with rollback copies. The repository guard contract now exists, but
the production systemd installation and automatic-rollback override are recorded
in the T101 production receipts.

The 2026-07-21 operations receipt configured the session-recording policy at
`90d` and an enabled 90-day lifecycle on the session-replay object-storage
bucket. The bucket was empty, session replay remains disabled, and no general
GRAF/PostHog object-storage lifecycle was changed. The approved-goal dashboard
now contains aggregate-only insights, but its refresh timestamp remains unset
while provider delivery is disabled. See
`specs/096-product-analytics-provider-rollout/validation/t101-posthog-operations-receipt-20260721.md`.

Analytics must degrade first. Normal GRAF workflows must not be starved by the
PostHog stack.

Disk-full behavior:

1. Mark PostHog readiness blocked.
2. Disable PostHog server/web/desktop delivery or set rollback mode.
3. Keep GRAF application workflows running.
4. Preserve metadata-only evidence of the blocker.
5. Restore PostHog only after backup/restore and free-space checks pass.

Resource-pressure behavior:

1. Stop provider delivery before product workflows are affected.
2. Keep dashboard caveats visible.
3. Run provider smoke after resource changes.
4. Record only status, threshold, and blocker code.

## Automated Runtime Guard

The repository includes a deliberately narrow guard at
`infra/scripts/posthog-runtime-guard.sh`. Production must run a reviewed,
root-owned copy from `/usr/local/libexec`, not the mutable application
checkout, through the systemd oneshot/timer pair
(`graf-posthog-runtime-guard.service` and `graf-posthog-runtime-guard.timer`)
once per minute, with `AccuracySec=1s` to avoid the default one-minute
coalescing delay. This is not a real-time guarantee; the existing sample
freshness limit remains strictly below 120 seconds.
The guard emits only aggregate metrics and threshold/blocker codes to stdout
and journald. It fails closed when host, Docker, or health metrics are
unavailable, validates that running analytics containers retain non-zero CPU
and memory limits, and never reads, prints, or copies provider secrets or event
payloads.

On a breach it logs an alert and, when the out-of-git environment sets
`GRAF_POSTHOG_GUARD_AUTO_ROLLBACK=1` with `GRAF_POSTHOG_GUARD_DRY_RUN=0`,
sets all product-analytics provider switches to their fail-closed values and
restarts only `rec-api`. Set `GRAF_POSTHOG_GUARD_STOP_STACK=1` in the reviewed
production override when the analytics containers must also be stopped to
remove resource pressure. The expected impact is a measurement gap; GRAF
readiness and normal product workflows remain the guarded health checks. A
rollback or stack-stop failure returns a non-zero status for systemd/alerting.
The runtime environment example is `infra/posthog/runtime-guard.env.example`.

The installed unit pins both `GRAF_POSTHOG_STORAGE_STATE_DIR` and
`GRAF_POSTHOG_STORAGE_STATE_FILE` to `/var/lib/graf-posthog-storage` inside its
write sandbox, even if the environment file specifies another location.
The T113 preflight accepts only the reviewed fixed paths, source bytes and
loaded critical systemd properties, with no drop-ins or extra commands.
Relocation requires a reviewed source and reader change; changing only the
environment or adding a drop-in keeps admission closed.
Manual collector runs retain their explicit path options.

Installation is a release/deploy step, not a local smoke side effect:

```sh
install -d -o root -g root -m 0755 /usr/local/libexec
install -o root -g root -m 0755 infra/scripts/posthog-runtime-guard.sh /usr/local/libexec/graf-posthog-runtime-guard.sh
install -o root -g root -m 0755 infra/scripts/posthog-capacity.py /usr/local/libexec/posthog-capacity.py
install -o root -g root -m 0644 infra/posthog/graf-posthog-runtime-guard.service /etc/systemd/system/
install -o root -g root -m 0644 infra/posthog/graf-posthog-runtime-guard.timer /etc/systemd/system/
install -o root -g root -m 0600 infra/posthog/runtime-guard.env.example /etc/graf-posthog-runtime-guard.env
systemctl daemon-reload
stat -c '%U:%G %a %n' /usr/local/libexec/graf-posthog-runtime-guard.sh /etc/graf-posthog-runtime-guard.env
# До запуска службы и timer выполните обязательную подготовку общей группы
# чтения состояния ниже, включая все три env-файла.
```

The checked-in environment example is observe-only (`AUTO_ROLLBACK=0`,
`DRY_RUN=1`, `STOP_STACK=0`). Before enabling automatic rollback, create a
separate root-owned production override, verify the dry-run receipt, and record
the operator approval. The contract test checks the thresholds, metadata-only
logging, fail-closed switches, secure install path, zero-restart execution, and
one-minute timer; it does not constitute a production timer receipt.

Install the collector, its helper and inventories using
`product-analytics-capacity-baseline.md` before starting the timer. The guard
requires both adjacent Python helpers. Preserve an existing reviewed environment
file during an upgrade; copying the example above is for a fresh installation.
Create both state directories before systemd starts with `ProtectSystem=strict`.
The guard directory is root-owned, group `TWOBRAIN_RUNTIME_SECRET_GID`
(explicitly selected for the API and persisted below), mode 2750; atomic JSON
and alert-state are 0640. The API uses its existing
supplementary group and a read-only bind mount. It cannot change the incident.

`capacity-budget.json` is an operator-owned acceptance record under the guard
directory, bound to the reviewed inventory and configuration SHA-256. A pending
or missing record keeps readiness closed while collection continues. It must
not be replaced with a test receipt or accepted before T097.

The guard writes `protection-state.json` before changing switches. Only a
running API container with every measurement switch read back as disabled
permits `protected`. A failed apply/readback remains `apply_failed` and retries,
even if the original symptom disappears. A successful incident stays closed
without further API restarts until the manual Restoration procedure succeeds.

## Threshold Scopes: Analytics First, Host Second

Feature `273-paid-traffic-analytics` splits the guard thresholds into two
independent scopes (FR-031, FR-032, SC-012). The split lives in
`infra/scripts/posthog-runtime-guard.sh` and is configured through
`infra/posthog/runtime-guard.env.example`. Every value below defaults to the
previously hard-coded threshold, so removing a line keeps production behaviour.
The analytics scope is evaluated first and may disable measurement only. The
host scope alone alerts only. A traffic spike with sufficient filesystem
headroom and analytics budget does not disable measurement. A shared filesystem
below 20% available separately triggers analytics protection, regardless of
which workload consumed it; below 10% it also raises the critical host alert.
Both reasons remain visible, with one successful protective transition.

Analytics scope — these reasons may disable measurement:

| Reason code | Condition | Threshold variable | Default |
| --- | --- | --- | --- |
| `analytics_node_unavailable` | Node availability: failed analytics probes | `GRAF_POSTHOG_GUARD_ANALYTICS_HEALTH_FAILURES` | `1` (one failed analytics probe) |
| `analytics_storage` | Available bytes on the analytics filesystem below the fixed floor | — | `<20 %`, exact bytes |
| `analytics_storage_budget` | Analytics allocated bytes reach the accepted absolute budget | operator budget record | `>= budget` |
| `analytics_delivery_lag` | Delivery lag at or above the limit | `GRAF_POSTHOG_GUARD_ANALYTICS_LAG_SECONDS` | `900` (`>=900 s`) |
| `analytics_queue_depth` | Ingest queue backlog at or above the limit | `GRAF_POSTHOG_GUARD_ANALYTICS_QUEUE_DEPTH` | `100000` (`>=100000`) |
| `analytics_queue_growth` | Ingest queue growth at or above the limit | `GRAF_POSTHOG_GUARD_ANALYTICS_QUEUE_GROWTH_PER_MIN` | `5000` (`>=5000` per minute) |
| `container_limits_missing` | Analytics container CPU/memory limits missing | — | any missing limit |
| `container_oom` | Container OOM-killed | — | more than `0` |
| `container_restarts` | Container restarts in the last 10 minutes | — | more than `2` |

Host scope — these reasons alert only and never disable measurement:

| Reason code | Condition | Threshold variable | Default |
| --- | --- | --- | --- |
| `host_load` | Host 1-minute load average at or above the limit | `GRAF_POSTHOG_GUARD_HOST_LOAD` | `11` (`>=11`) |
| `host_memory` | Host available memory below the limit | `GRAF_POSTHOG_GUARD_HOST_MEMORY_MIB` | `16384` (`<16384 MiB`) |
| `host_disk` | Available bytes on the host filesystem below the fixed floor | — | `<10 %`, exact bytes |
| `host_product_probe_unavailable` | GRAF product readiness probe failing | `GRAF_POSTHOG_GUARD_HOST_HEALTH_FAILURES` | `2` (2 consecutive minutes) |

`GRAF_POSTHOG_GUARD_AUTO_ROLLBACK=1` with `GRAF_POSTHOG_GUARD_DRY_RUN=0` may now
disable measurement only for analytics-scope reasons. Host-scope reasons never
disable measurement, never edit the provider switches, and only raise an alert.
SC-012 assumes accepted capacity and sufficient filesystem headroom. It does
not override shared-filesystem protection under FR-032. These are target T116
requirements; the existing runtime still needs its implementation and acceptance.

Unreadable analytics probes are reported as an analytics alert, not as a silent
pass: `analytics_delivery_lag_unavailable` when the delivery-lag probe cannot be
read and `analytics_queue_metric_unavailable` when the queue metric cannot be
read. Both are alert-only while `GRAF_POSTHOG_GUARD_ANALYTICS_STRICT_METRICS=0`.
Set `GRAF_POSTHOG_GUARD_ANALYTICS_STRICT_METRICS=1` only after the first
production receipt proves the probes are readable; from then on a broken probe
disables measurement instead of passing silently.

The same `*_unavailable` shape covers every other unreadable probe, and none of
them disables measurement by itself: `docker_unavailable` and
`docker_inspect_unavailable` when the container runtime cannot be queried,
`posthog_containers_missing` when no analytics container is running,
`restart_metric_unavailable`, `restart_history_unavailable` and
`restart_state_unavailable` for the restart counters, and
`host_load_unavailable`, `host_memory_unavailable`, `host_disk_unavailable` and
`host_clock_unavailable` for the host sensors. A report that lists an
`*_unavailable` code means the guard could not verify that probe, so the
threshold behind it is unproven for that minute rather than satisfied.

The alert path adds its own codes when the notification itself is the problem:
`alert_channel_unavailable` when the channel probe fails, `guard_state_missing`
and `guard_state_stale` when the guard state file is absent or older than
`GRAF_ANALYTICS_ALERT_STATE_MAX_AGE_MINUTES`, `alert_delivery_failed` when
delivery fails on every transport, and `alert_owner_unnamed` when the fired rule
resolves to a role that the environment does not name. The complete machine-
readable inventory of every code, its scope, severity, owner role and escalation
window is `infra/posthog/alert-rules.txt`.

The analytics thresholds are justified by a measured baseline, not by a guess:
the absolute volume per storage class, the growth per day, and the growth per
1000 events are recorded in `docs/analytics/product-analytics-capacity-baseline.md`.
Until that measurement is executed and filed, every baseline row stays
`pending operator receipt`.

Each run writes a metadata-only state file to
`$GRAF_POSTHOG_GUARD_STATE_DIR/alert-state`, default
`/var/lib/graf-posthog-runtime-guard/alert-state`. It carries no visitor or user
data and no secrets:

| State key | Meaning |
| --- | --- |
| `alert_state_version` | State schema version |
| `recorded_at`, `recorded_at_epoch` | When the sample was written |
| `result` | `pass` or `alert` |
| `breach_scope` | `analytics`, `host`, or `analytics+host` |
| `analytics_scope`, `host_scope` | Per-scope `pass`/`alert` verdict |
| `analytics_breaches`, `host_breaches` | Breach codes observed in each scope |
| `analytics_disable_reasons` | Analytics breach codes that may disable measurement |
| `measurement_action` | `not_requested`, `blocked_dry_run`, `disabled`, or `failed` |
| `load_1m`, `memory_mib`, `disk_free_percent` | Host metrics |
| `delivery_lag_seconds`, `queue_depth`, `queue_growth_per_min` | Analytics metrics |
| `container_count`, `oom_count`, `restart_count` | Container metrics |
| `health_failures`, `analytics_health_failures` | Consecutive probe failures per scope |
| `product_impact` | `measurement_gap_only` |

The external alert path is `infra/scripts/alert-analytics-degradation.sh`
(Telegram), with a delivery deadline of at most 15 minutes from the start of a
degradation (SC-009). The systemd timers are
`infra/posthog/graf-analytics-degradation-alert.timer` (every 5 minutes) and
`infra/posthog/graf-analytics-alert-channel-check.timer` (every 15 minutes,
independent channel-outage detection, FR-056). Like the guard, these units are
installed and enabled as a release/deploy step, not by a local smoke run. The
training alert that proves the deadline is
`infra/scripts/alert-analytics-degradation.sh --drill`. No production drill
exists yet, so the SC-009 delivery receipt is `pending operator receipt`.

### Полная потеря целевого сервера

Локальные timer и внешний получатель Telegram сами по себе не обнаруживают
полную потерю `2brain.dev`. Целевой контракт research §5 требует независимого
наблюдателя на существующем `astraglobal`: systemd каждые 60 секунд,
GET публичного `/api/v1/health/live`, timeout 10 секунд, обычная TLS-проверка,
HTTP 200 и ожидаемый JSON. Два последовательных неуспеха дают
`target_unreachable` и прямую отправку в Telegram без участия целевого сервера.
Недоставленное/неизвестное не считается PASS; канал проверяется независимо
через API и локальный журнал. Секреты только root 0600 вне репозитория.
Обработка посетителей и архивы на наблюдатель не копируются. Требуется
изолированная проверка непрерывного отказа и фактическая доставка ≤15 минут;
до реализации и receipt T119 монитор не объявляется установленным. При потере
всего сервера доступность продукта не сохраняется. Это отдельный сценарий
от отключения только аналитики. Реальные учебные сообщения ждут конкретного
поручения владельца, а не общего разрешения на локальные проверки.

## Alert Rules And Named Owners

FR-055 requires a named owner for every alert rule, and FR-054 forbids visitor
and user data in the alert body. The machine-readable rule inventory is
`infra/posthog/alert-rules.txt`. It is line-oriented, with one `rule` line per
rule, and its header states the format:

```text
rule code=<code> scope=<analytics|host|backup|restore|retention|alerting> \
     owner_role=<role> severity=<critical|warning> escalate_after_minutes=<n> \
     requirement=<FR-030|FR-031|FR-032|FR-033|FR-035|FR-036|FR-051|FR-056>
```

Field meaning:

| Field | Meaning |
| --- | --- |
| `code` | The exact rule code the guard, the backup task, the restore verification task, the retention task, or the alert channel check emits |
| `scope` | `analytics` or `host` for the guard rules; `backup`, `restore`, `retention`, or `alerting` for the scheduled tasks and the alert path itself |
| `owner_role` | The responsible role, for example `analytics_operator`, `infra_operator`, or `product_owner` |
| `severity` | `critical` or `warning` |
| `escalate_after_minutes` | How long the rule may stay unacknowledged before escalation |
| `requirement` | The requirement the rule implements |

The file groups rules by scope: analytics rules that may disable measurement,
host rules that never disable measurement, backup and restore rules, retention
rules, and the alert-path rules used for independent channel-outage detection.
A rule without an owner role is a configuration error.

The committed file is installed as a root-owned configuration file on the
analytics server (`/etc/graf-analytics-alert-rules.txt`, overridable through
`GRAF_ANALYTICS_ALERT_RULES_FILE`). The alert script reads the owner role for a
fired rule code from it, resolves the role to a named owner from the
environment, and reports `alert_owner_unnamed` when the role has no name. A
checkout whose alert script cannot read the rules file treats every rule as
`unassigned`, which is why the file must be installed and kept in sync with the
repository before readiness is claimed.

The concrete named owner is never committed. This repository records roles and
statuses only, so the operator names the responsible person in the out-of-git
environment file (`GRAF_ANALYTICS_ALERT_OWNER_INFRA_OPERATOR`,
`GRAF_ANALYTICS_ALERT_OWNER_ANALYTICS_OPERATOR`,
`GRAF_ANALYTICS_ALERT_OWNER_PRODUCT_OWNER`). When the environment does not name
the owner, the alert still goes out and carries `alert_owner_unnamed`, so the
gap is visible in the channel and in journald instead of passing silently. No
owner assignment receipt exists yet: it is `pending operator receipt`.

## RBAC And Audit Model

Committed evidence may use roles and statuses only, not personal names or
emails.

Minimum roles:

- infrastructure operator: manages stack, secrets, TLS, backups, restore;
- product analytics operator: manages project settings and event/dashboard
  configuration;
- dashboard viewer: reads aggregate dashboards;
- campaign reviewer: may inspect campaign-facing reports only after campaign
  readiness is separately approved.

Audit expectations:

- access changes are reviewed;
- export creation is reviewed;
- replay flag changes are reviewed;
- retention changes are reviewed;
- provider configuration changes are reviewed.

Access review receipt (initial state, 2026-07-21): a pending `ADMIN`
invitation exists for a second trusted operator, but the active membership
count is still one because the invitation had not been accepted. The initial
receipt was recorded before the SMTP follow-up below.
The invitee must set their own password and enable MFA. Until then, the
owner-only access boundary remains open and provider delivery stays fail-closed.

SMTP follow-up (2026-07-21): the existing invitation was resent through the
shared Postal contour and PostHog recorded successful message delivery. The
invite remains pending until the invitee accepts it and enables MFA; this does
not by itself close the independent RBAC/audit gate.

### Two Operators And Mandatory Second Factor

FR-037 requires at least two analytics operators and a mandatory second factor.

- Access requires at least two analytics operators holding an accepted
  membership. One accepted operator plus one pending invitation is one operator,
  not two.
- The second factor (TOTP) is mandatory. It must be enrolled before any provider
  access is used, not after: an account that has not enrolled TOTP may not read
  dashboards, change project settings, create exports, or review audit events.
- An invitation that is not accepted does not count as a second operator, does
  not close the RBAC/audit gate, and does not allow provider delivery to be
  turned on.
- Until two accepted operators with enrolled TOTP exist, the owner-only access
  boundary stays open, analytics readiness stays blocked, and GRAF provider
  delivery stays fail-closed. The 2026-07-21 receipt above records exactly that
  state, and this rule keeps it in force.

### Operator Change And Access Revocation Procedure

FR-060 requires access to be revocable, not only grantable. An access change
follows this order and is recorded before provider delivery resumes:

1. Revoke the membership on the same day as the role change. Do not leave an
   unused privileged account for a later cleanup.
2. Rotate every provider credential the removed operator could read, so the old
   credential cannot be reused after the membership is gone.
3. Review the provider audit log for the removal window and confirm that no
   action after the revocation belongs to the removed operator.
4. Keep GRAF provider delivery fail-closed until the review is recorded. A
   revocation that has not been reviewed is not a finished revocation.
5. Record a metadata-only receipt: roles, statuses, and dates only. Never record
   personal names, emails, account identifiers, credential values, or provider
   payloads here or in any other committed evidence.

A periodic access review is required even when nothing changed. The review
confirms the accepted operator count, TOTP enrollment status, that removed
access is actually revoked and not merely intended, and that the installed guard
copy on the server still matches the reviewed repository revision (FR-038). The
review interval is an owner decision recorded with the receipt; access review
and operator-change receipts remain `pending operator receipt` until then.

## Backup And Restore

The detailed procedure lives in `infra/posthog/backup-restore.md`.

The runbook must always identify:

- volumes included in backups;
- volumes excluded from backups;
- retention for backup artifacts;
- restore rehearsal command sequence;
- evidence format;
- failure and rollback behavior.

Evidence remains metadata-only.

Historical backup/restore receipt (does not satisfy current T118): on 2026-07-18 the generated runtime volume set
(relational data, ClickHouse, Kafka/Redpanda, Redis, object/blob storage, Caddy,
and coordination volumes) passed a metadata-only archive integrity check and
an isolated restore rehearsal. The restored web health endpoint returned `200`,
the rehearsal volumes were removed, and GRAF stayed ready. Full PostHog
operational readiness is still gated by the separate resource, RBAC/audit,
retention/lifecycle, and dashboard-freshness reviews.

Backup retention:

- current F273 target keeps the last 7 successful complete local sets, minimum 2,
  in `2brain.dev:/var/backups/graf-posthog` with root-only access; each carries
  the retained `until_decision` history, not just seven days of events;
- offsite copies are not required by the owner decision of 2026-10-22; losing
  the host/disk may lose all history. See `infra/posthog/backup-restore.md`;
- T117 local writer/readiness/alerts no longer require upload; installation and T118 remain pending. The historical upload requirement
  must not be bypassed by changing just one threshold;
- never commit backup archives or content-bearing exports;
- record restore rehearsal status before live readiness claims.

### Действующее решение о хранении — 21.10.2026

IP и допустимая аналитика хранятся в явном режиме `until_decision` без удаления
по возрасту; отдельное решение/обязательное требование на удаление исполняется
в своём сроке. IP не добавляется в обезличенный агрегат или внешние события.
Сессии, разрешения и окно атрибуции 90 дней не продлеваются.

T109–T111 остаются открыты до операторского применения и приёмки. Перед
установкой сверить старые таймеры, TTL и политики провайдера. Скрипты ниже
реализуют целевой режим, но наличие кода не подтверждает настройку сервера.
После восстановления старой копии повторить проверку до включения измерения.

### Scheduled Backup, Restore Verification, And Retention

Feature `273-paid-traffic-analytics` adds the automation that turns the manual
procedure above into a scheduled, evidence-producing path (FR-033, FR-035,
FR-036, FR-051, FR-052).

| Artifact | Schedule | State file | Contract |
| --- | --- | --- | --- |
| `infra/scripts/backup-posthog.sh` | daily systemd timer `graf-posthog-backup.timer`, `OnCalendar=*-*-* 02:30:00` | `/var/lib/graf-posthog-backup/backup-state` | Target: last 7 verified complete local sets, minimum 2. No offsite requirement in this stage; T117 local candidate; installation pending. A failed/partial run blocks readiness and cannot evict good sets |
| `infra/scripts/verify-posthog-restore.sh` | systemd timer `graf-posthog-restore-verify.timer`, days 1 and 15, `OnCalendar=*-*-01,15 04:30:00` | `/var/lib/graf-posthog-backup/restore-state` | Historical v1 extraction/file-count path; does not satisfy current T118 or open updated readiness |
| `infra/scripts/enforce-product-analytics-retention.sh` | daily systemd timer `graf-posthog-retention-enforce.timer`, `OnCalendar=*-*-* 03:15:00` | `/var/lib/graf-posthog-retention/retention-state` | Verifies explicit until_decision policy and absence of event TTL; never deletes rows |
| `infra/scripts/apply-posthog-event-ttl.sh` | operator migration after isolated validation | — | Removes the old event TTL with `infra/posthog/clickhouse-retention.sql`; requires explicit `GRAF_PRODUCT_ANALYTICS_RETENTION_MODE=until_decision` |

Проверка хранения читает наличие таблиц `anonymous_page_aggregate_buckets`,
`public_visit_attributions`, `client_acquisition_attributes` и метаданные
`posthog.sharded_events`. DELETE/UPDATE/TRUNCATE в ежедневной задаче нет.
Readiness требует `recorded_at_epoch`: только 0 ≤ возраст <26 часов;
нет времени, неверное/будущее время или возраст ≥26 часов блокируют готовность.
После восстановления хранилища прежняя запись недействительна до новой
проверки. Инвалидация в полном рабочем пути восстановления ещё входит в T118.
Отсутствующий или неизвестный режим, старая переменная
`POSTHOG_EVENT_RETENTION_DAYS`, отсутствующая таблица, неизвестное состояние или
оставшийся TTL блокируют результат. Данные провайдера, платёжные метаданные и
сетевой IP-журнал эта задача не удаляет; IP-writer остаётся закрыт по T110.

The committed units run the installed copies in `/usr/local/libexec` and read
root-owned environment files (`/etc/graf-posthog-backup.env`,
`/etc/graf-posthog-retention.env`). The installed names differ from the
repository names, so the two cannot be confused by accident:

| Unit | Installed script | Repository source | Environment file |
| --- | --- | --- | --- |
| `graf-posthog-backup.{service,timer}` | `/usr/local/libexec/graf-posthog-backup.sh` | `infra/scripts/backup-posthog.sh` | `/etc/graf-posthog-backup.env` |
| `graf-posthog-restore-verify.{service,timer}` | `/usr/local/libexec/graf-posthog-restore-verify.sh` | `infra/scripts/verify-posthog-restore.sh` | `/etc/graf-posthog-backup.env` |
| `graf-posthog-retention-enforce.{service,timer}` | `/usr/local/libexec/graf-posthog-retention-enforce.sh` | `infra/scripts/enforce-product-analytics-retention.sh` | `/etc/graf-posthog-retention.env` |
| `graf-analytics-degradation-alert.{service,timer}` | `/usr/local/libexec/graf-analytics-degradation-alert.sh` | `infra/scripts/alert-analytics-degradation.sh` | `/etc/graf-analytics-alert.env`, `/etc/graf-posthog-runtime-guard.env`, `/etc/graf-posthog-backup.env` |
| `graf-analytics-alert-channel-check.{service,timer}` | `/usr/local/libexec/graf-analytics-degradation-alert.sh --check-channel` | `infra/scripts/alert-analytics-degradation.sh` | `/etc/graf-analytics-alert.env`, `/etc/graf-posthog-runtime-guard.env` |
| `graf-posthog-runtime-guard.{service,timer}` | `/usr/local/libexec/graf-posthog-runtime-guard.sh` | `infra/scripts/posthog-runtime-guard.sh` | `/etc/graf-posthog-runtime-guard.env` |

Install each source with `install -o root -g root -m 0755`, install the unit
files with mode `0644`, install the environment files with mode `0600`, then run
`systemctl daemon-reload`. The alert channel check is the same installed script
with `--check-channel`, which is why the two alert units share one file. The
alert units also read the guard and backup environment files because they need
the same state-file paths the guard and the backup task write.

### Подготовка общей группы чтения состояния

Перед первым запуском guard, backup, retention и включением их timers создайте
все три env-файла из соответствующих примеров; при обновлении сохраните их
проверенные параметры. От root выполните блок ниже, передав
`TWOBRAIN_RUNTIME_SECRET_GID`, уже выбранный и проверенный для API штатным
развёртыванием. Значение по умолчанию не подставляется. При смене группы API
повторите этот шаг до следующего запуска служб. Архивы остаются root-only.
Переменная перед `systemctl start` не попадает в окружение отдельной службы:
службы читают именно эти файлы. Не выводите их содержимое в журнал.

```bash
(
  set -euo pipefail
  gid="${TWOBRAIN_RUNTIME_SECRET_GID:?Укажите выбранную для API группу}"
  [[ "$gid" =~ ^[1-9][0-9]{3,9}$ ]] && (( gid <= 2147483647 )) || exit 2
  files=(/etc/graf-posthog-runtime-guard.env /etc/graf-posthog-backup.env /etc/graf-posthog-retention.env)
  for file in "${files[@]}"; do
    [[ -f "$file" && ! -L "$file" ]] || exit 2
  done
  temp="$(mktemp)"
  trap 'rm -f -- "$temp"' EXIT
  for file in "${files[@]}"; do
    awk -v gid="$gid" '
      !/^[[:space:]]*TWOBRAIN_RUNTIME_SECRET_GID[[:space:]]*=/ {print}
      END {print "TWOBRAIN_RUNTIME_SECRET_GID=" gid}
    ' "$file" > "$temp"
    install -o root -g root -m 0600 "$temp" "$file"
  done
)
```

Только после успешного завершения блока и остальных проверок принятой
установки запускайте соответствующие службы и включайте timers. Ненулевой
результат требует исправления конфигурации до запуска. Для первого guard
сохраните `DRY_RUN=1` в его env-файле. Проверка штатного блока на временных
файлах не доказывает установку или читаемость состояния настоящим API.

systemd evaluates `OnCalendar` in the
server timezone: keep the analytics server on UTC so `02:30`, `04:30`, and
`03:15` are UTC times, and record the timezone with each receipt.

Категории `measurement_events`, `anonymous_aggregate`, `visit_attribution` и
`acquisition_attribute` имеют `retention_mode=until_decision`,
`retention_days=none`, `enforcement=decision_required`. Старые receipts с
365/1095/90 днями не подтверждают новую политику и блокируются readiness.
Неизвестный режим не означает разрешение на бессрочное хранение.

Операторская миграция удаляет только метаданные TTL, без DELETE и MATERIALIZE:

```sh
GRAF_PRODUCT_ANALYTICS_RETENTION_MODE=until_decision infra/scripts/apply-posthog-event-ttl.sh --dry-run
# --execute только после проверки учебного набора и разрешённого выпуска.
```

`ALTER TABLE posthog.sharded_events REMOVE TTL` применяется только при наличии
TTL и проверяется повторным чтением метаданных. Повторный запуск без TTL ничего
не меняет. `events` и `writable_events` — распределённые таблицы; отдельные
политики replay/object storage и настройки проекта проверяются оператором.
Отсутствие event TTL не подтверждает их состояние. Режим не включает replay.

Отдельное удаление при утрате основания не вычисляет срок из срока хранения.
`plan_processing_stop(..., deletion_deadlines={category: deadline})` принимает
отдельные сроки; неполный план не исполняется и не закрывает случай, обработка
остаётся остановленной. Оператор фиксирует основание, охват, ответственного и
результат. Удаление у внешнего получателя остаётся запросом, не доказанным purge.

A failed backup raises an alert (FR-051); a failed restore verification blocks
the analytics readiness claim (FR-035, FR-051). These timers are installed and
enabled as a release/deploy step, not by a local smoke run. Scheduled backup,
restore-verification, retention-enforcement, TTL application, and
local-complete-set migration receipts are all `pending operator receipt` until they run
on the analytics server.

## Analytics Readiness Blockers

Analytics readiness is blocked by the blockers reported in the
`analytics_operations` block of `GET /api/v1/product-analytics/catalog`, under
`providers.analytics_operations.blockers` (FR-034, FR-050, FR-051, FR-053). A
blocker list is part of the readiness claim: it cannot be overridden by a
technical flag, it blocks the claim itself once live provider delivery is
claimed, and a readiness verdict that ignores a reported blocker is a
configuration error rather than a ready state.

| Blocker code | Meaning |
| --- | --- |
| `backup_state_unavailable` | The backup state file is missing or unreadable |
| `backup_missing` | No stored analytics backup copy exists |
| `backup_stale` | The newest copy is older than the recovery-point objective |
| `backup_set_unverified` | Missing version-2 complete-set proof; old directory names and markers do not qualify |
| `backup_copy_count_below_minimum` | Fewer than the minimum number of stored copies are present |
| `restore_verification_missing` | No successful restore verification is recorded |
| `restore_verification_stale` | The last successful verification is older than the verification objective |
| `restore_verification_failed` | The last verification attempt failed |
| `retention_state_unavailable` | The retention state file is missing or unreadable |
| `retention_category_missing:<category>` | A required retention category is absent from configuration |
| `retention_term_missing:<category>` | A configured category has no valid explicit retention mode (FR-050) |
| `retention_mode_conflict:<category>` | The declared policy conflicts with age deletion |
| `retention_enforcement_unverified:<category>` | The policy has no successful verification |

Defaults for every threshold above:

| Setting | Default | Meaning |
| --- | --- | --- |
| `GRAF_POSTHOG_BACKUP_MAX_AGE_HOURS` | `26` | Completed full set: 0 ≤ age <26 hours; failed/future/unknown blocks (T117; actual installation pending) |
| `GRAF_POSTHOG_RESTORE_MAX_AGE_DAYS` | `30` | Successful restore verification not older than 30 days (SC-010) |
| `GRAF_POSTHOG_BACKUP_MIN_COPIES` | `2` | At least two stored copies |
| `GRAF_POSTHOG_BACKUP_MIN_OFFSITE_COPIES` | target `0`, runtime migration pending | Owner accepted local-only copies; do not change this alone to claim readiness |

The blocker list carries codes and counts only. It must never expose payload
data, provider secrets, private host paths, or personal data, and the readiness
state remains `blocked` until the underlying condition is fixed and verified.

## Storage Capacity And Growth Measurement

The analytics scope thresholds in this runbook (queue growth, storage fill) are
only defensible against a measured baseline, so the load check required by
FR-039 and the growth rate required by SC-012 are recorded in
`docs/analytics/product-analytics-capacity-baseline.md`.

```sh
infra/scripts/measure-posthog-storage-growth.sh --window-hours 24
infra/scripts/measure-posthog-storage-growth.sh --status
```

| What | Where |
| --- | --- |
| Measurement script | `infra/scripts/measure-posthog-storage-growth.sh` |
| Committed result table | `docs/analytics/product-analytics-capacity-baseline.md` |
| Stored sample for the next comparison | `/var/lib/graf-posthog-storage/storage-growth-state` |
| Analytics storage guardrail | `GRAF_POSTHOG_GUARD_ANALYTICS_DISK_FREE_PERCENT`, default `20` |

The script reports storage sizes and event counts only; it never reads event
content, and it does not change retention, configuration, or the running stack.
Run it twice with at least 24 hours of ordinary traffic between the runs: the
second run then records `growth_basis=previous_sample`, which is the only
measured baseline. A results table whose cells still read
`pending operator receipt` means the load check has not been performed and the
baseline may not be quoted as evidence.

## Move-Out Procedure

When moving PostHog to a separate analytics server:

1. Keep event names, approved field contracts, identity rules, disclosure copy,
   and dashboard definitions stable.
2. Prepare the new analytics host with equivalent secrets, volumes, resource
   limits, TLS, and backups.
3. Restore or migrate PostHog data using the backup/restore procedure.
4. Update DNS and runtime PostHog host configuration.
5. Run provider smoke.
6. Confirm GRAF health.
7. Record only metadata-only evidence.

If move-out fails, restore the previous endpoint or disable PostHog delivery.
The expected product impact is a measurement gap only.

## Rollback

Rollback must be able to disable:

- server-mediated PostHog delivery;
- web-direct PostHog delivery;
- desktop-direct PostHog delivery;
- autocapture;
- session replay;
- analytics domain exposure when required.

Normal product workflows must continue.

## Validation Commands

Implementation evidence should record pass/fail summaries for:

```sh
docker compose -f infra/posthog/docker-compose.posthog.yml config
infra/scripts/run-product-analytics-provider-smoke.sh
infra/scripts/validate-product-analytics-provider-pages.sh
infra/scripts/rollback-product-analytics-providers.sh
infra/scripts/cd-remote.sh --dry-run
```

Do not run future production deploys or PostHog stack changes from this runbook
without explicit release approval.


### T117: local-only complete-set installation

Install the updated backup writer and its inventory together, with the matching
API/alert consumers and read-only API state mount. The root-owned state directory
uses the existing runtime-reader group (2750); state files are 0640. Archives and
manifests remain in the root-only backup directory (0700, files 0600). API never
receives archive access. The completion marker is written after archive persistence;
failed/incomplete/corrupt sets do not count or evict usable sets. Keep seven verified
complete sets; require two before readiness. Old sets without proof remain untouched,
not silently upgraded. Metadata state version2 is required. No external storage is
required, and complete host/disk loss can lose all history. T118 consistent restore,
real receipts and delivery remain separate gates.

Count and rotate only sets matching the current inventory SHA-256, project and
resolved volume set. Incompatible historical sets stay intact and do not count
toward the current two-copy gate. Completion markers lacking a project binding
are historical evidence and cannot be upgraded by editing the marker.
The retention verifier also publishes its 0640 receipt under a root-owned 2750
directory using the API runtime-reader group; the API receives only a read-only
bind at `/run/graf-analytics-retention`, never writable access to host state.


### T118: переход потребителей на согласованное доказательство

API и оповещения больше не принимают исторический tar-only v1 как проверку
восстановления. Требуются краткий v2 по
[operations](../../specs/273-paid-traffic-analytics/contracts/operations.md#формат-краткого-результата-t118-v2)
и полный закрытый отчёт. Будущее время, возраст ≥30 суток, неполные классы,
отсутствие нативного чтения/чтения PostHog/очистки/проверок хранения и удалений
блокируют готовность. Параметр возраста не расширяет 30 суток.

Это миграция потребителей, не готовый новый механизм восстановления.
Старый скрипт остаётся v1 до полного T118; расписание или ручной запуск
старого скрипта не закрывают гейт. Синтетические результаты в provider smoke
подтверждают обработку контракта, а не реальное восстановление. Установка
потребителей выполняется общим выпуском; отдельно подменять рабочий receipt
или включать измерение нельзя. Полная потеря локальных копий означает пробел
истории; пустая новая установка не доказывает восстановление.


## Независимый наблюдатель T119

Подготовлен `infra/scripts/check-graf-availability.sh` и отдельные
`graf-external-availability.service/.timer` для существующего `astraglobal`.
Штатная установка через выпуск размещает исполняемый файл и существующий
`alert-analytics-degradation.sh` как `/usr/local/libexec/graf-analytics-degradation-alert.sh`,
а service/timer — в systemd. Наблюдатель не получает доступ к БД, Docker
или SSH целевого сервера. Новый сервер и новое хранилище не создаются.

Проверка раз в 60 секунд: HTTPS GET health/live, timeout 10 секунд,
HTTP 200 и JSON status=ok. Первый отказ — degraded; два подряд —
target_unreachable. Неизменная успешно доставленная тревога повторяется
через 60 минут. Ошибка отправки не создаёт receipt; повторяется на следующем
запуске. Восстановление фиксируется и при необходимости доставляется отдельно.
Проверка getMe/getChat выполняется независимо от цели и локального guard;
channel_unavailable остаётся в закрытом состоянии и журнале systemd.

Root-owned конфигурация `/etc/graf-analytics-alert.env` с правами 0600
использует уже существующие закрытые token/chat и владельца infra_operator.
Токен, адресат и ответы API в состояние наблюдателя не попадают.
Состояние — `/var/lib/graf-external-availability/state.json`, каталог 0700.
`check-graf-availability.sh --status` отказывает при неизвестном состоянии
или возрасте от 180 секунд. `--dry-run` не проверяет сеть и не отправляет
сообщения. `--execute` предназначен для принятой установки наблюдателя.

Это описание подготовленного кода. Перед заявлением о работе монитора
нужны exact-SHA CI, штатная установка на astraglobal, проверка таймера,
изолированная цель и конкретно разрешённая учебная доставка за ≤15 минут.
Реальную цель ради учебной тревоги не отключать.


## Ресурсная область локального периода — 30.10.2026

Нормативный [контракт](../../specs/273-paid-traffic-analytics/contracts/operations.md#ресурсная-область-local_only--t113t116-30102026)
различает posthog и graf-local. Для local collector передают `--scope graf-local`,
guard получает GRAF_ANALYTICS_GUARD_SCOPE=graf-local; это не разрешает запись.
Sample/alert3 и protection/receipt2 требуют ту же область, новый inventory/config
и принятое бюджетное основание. Старый state не переносится автоматически.
Оставшиеся PostHog данные и выделенные аналитические архивы считаются полностью.
Полные смешанные GRAF backups/staging не прибавляются целиком к analytics sum:
доля неизвестна, точный90дневный прогноз её не заявляется. Резерв их настоящего
FS обязателен. Поддержан только parent /opt/projects/2brain-rec/backups;
TWOBRAIN_BACKUP_DIR — canonical прямой child на том же FS без links. Missing
parent создаёт отдельно trusted provisioning, guard этого не делает. Local
использует app/actual roots/backup FS, не требует absent PostHog path и не
вызывает ClickHouse даже после24ч. Provider-only показатели — not_applicable.
Installed jobs/cron/overrides/staging требуют отдельного полного гейта;
PostgreSQL staging — привязанный FS либо доказанный tmpfs с memory guard.
Верхний оператор до stop отдельно проверяет место для двух полных копий,
restore target и staging. Порог128GiB, резерв20%/10%, T097 и срок21.11 прежние.
Рабочая установка и миграция state1 этим описанием не подтверждаются.

## Обновление защиты до версии 3 с областью измерения (T113)

Состояние выборки и оповещения теперь версии 3, состояние защиты и квитанция
восстановления — версии 2, и все они привязаны к области измерения. Старое
состояние версии 1 не переносится автоматически: защита остаётся закрытой
(`protection_state_unverified`), пока владелец явно не решит судьбу файла.
Помощники, защиту и оповещение устанавливают вместе и в таком порядке: сначала
помощники сбора и ёмкости, затем решение по состоянию защиты, затем скрипт
защиты, затем скрипт оповещения. Смешанные версии не ломают службы, но дают
постоянные оповещения до полной установки. Этот срез установку не выполняет.
