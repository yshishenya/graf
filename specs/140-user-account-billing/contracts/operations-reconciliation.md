# Contract: operations, reconciliation and launch

Текущий срез T075 от 30.10.2026: [контракт внутреннего импорта](registry-operator-import.md)
задаёт B1–B3 и имеет приоритет для этого входа. Действующие правила
F272/F278/F199 перечислены в [Scope Summary](../spec.md#scope-summary).
Состояния registry gap `detected|resolved` относятся к проверке и восстановлению
отчёта. Общая система инцидентов и запуск биллинга требуют своей приёмки.

## Scheduled operations

- Планировщик продления проверяет право и состояние подписки под блокировкой.
  F272 FR-015/016 и [F278 FR-012–014](../../278-production-billing/spec.md#requirements-mandatory)
  допускают до одной новой попытки в каждом из трёх окон
  [−72,−48), [−48,−24), [−24,0) часов до окончания оплаченного периода.
  Пропущенные окна не догоняются. При неизвестном результате предыдущей
  попытки новая операция запрещена. Отмена и отзыв согласия блокируют
  будущие отправки, сохраняя оплаченный срок. Без подтверждённого продления
  в момент окончания срока действует Free без льготного периода.
- Unknown-resolution poller reuses and reads the same operation. Confirmed late renewal for the same authorized payer grants the full paid term once, including after recurring refusal (F278 FR-041). Refusal still blocks future sends. Independent inability to provide service remains a reconciliation outcome; GRAF does not create a refund case. Final failure enables manual resume under the existing rules.
- Webhook worker and stuck-object poller perform authoritative GET and the same transition function.
- Storage reservation expiry/TrackArtifact projection reconciliation, transient-media terminal hook plus 15-minute/24-hour purge deadlines, fair-use 24-hour review deadline, co-termed add-on application, promo cleanup, 7/30-day credit maturity/expiry/application and notices use deterministic keys and restart-safe workflow registration.
- Playback quota reconciliation proves `used = sum(active validated canonical meeting-review.m4a TrackArtifact.byte_length)` and excludes source WAV/replica/backup/transient bytes. Source-WAV reconciliation proves every controlled track has lifecycle state; normal purge occurs only after transcript import, active playback verification and approved policy/deadline, while accepted deletion/account close uses mandatory purge precedence. Missing normal-retention gates retain recovery data and alert instead of deleting.
- Account-close workflow persists exact `finalize_at`, waits the versioned seven-day cooling timer, accepts cancel signal, rechecks ownership, fans out existing deletion activities, waits terminal/declared-limit states and finalizes idempotently across worker restart.
- Daily reconciliation compares GRAF ledger, YooKassa API/list and audited official CSV sets. Payments/refunds are separate required report kinds bound to shop/environment/schema/language/config; completeness requires every declared part or an expected empty report for each kind/date. Replacement, missing, empty, duplicate and malformed states create owned gaps. SFTP is deferred.
## Payment shutdown and recovery

При инциденте применяется [штатный порядок выключения оплаты и отката](../../../docs/runbooks/billing-launch.md#6-выключение-оплаты-и-откат).
Для отдельно разрешённого развёртывания выключают checkout и сохраняют
наблюдение за провайдером. По работающим службам подтверждают запрет новых
checkout, zero-binding и автоматических списаний, а также продолжение
webhook, GET/list и сверки начатых операций. Отмена, отказ от сохранённых
платёжных данных, история, поддержка, локальные Record/Stop, удаление и
экспорт доступны. Возвраты выполняются в кабинете продавца. Внешние
согласования запуска сохраняются после удаления runtime `billing_launch_gates`
по F199.

Напоминания и повтор Postal следуют [договору уведомлений](notifications-support.md)
и [плану T048/T068](../plan.md#t048t068-проверка-права-отправителем-напоминания--08122026).
Сохранённая попытка и право получателя проверяются отдельно от денежного
выключателя. Подтверждённый временный отказ Postal без приёма допускает
повтор через 60 секунд или позже от отметки PostgreSQL, сохранённой после
ответа. Перед повтором выполняется новое взятие с проверкой права и адреса.
Ключ сохраняется, общий предел — пять попыток. При неизвестном приёме
автоматический повтор запрещён. При откате требуется проверенный
совместимый отправщик либо подтверждённая остановка прежнего отправщика
с сохранением очереди до безопасного возобновления.

## Observability

Metrics: create/success/cancel by safe reason, unknown age, webhook lag/dedupe, authoritative-read failure, immediate-Free count, duplicate prevented, storage used/reserved/capacity/gap classes, transient purge deadline/missed-SLA privacy incident, source-retention due/reopened/purged/terminal-unknown counts and exact-byte evidence gaps, fair-use review deadline/appeal state, add-on/time-credit jobs, observed provider-refund/receipt reconciliation, notice and registry gaps. No refund request/SLA/status metric exists. Alerts contain no amount/email/method/code/provider id.

## Incident lifecycle

Missed transient/source-WAV purge, source gate reopening or terminal-unknown rows, orphan lifecycle rows, quota projection mismatch
and payment/registry gaps enter the same durable lifecycle:
`detected → contained → owner_assigned → notified → investigating →
resolved|accepted_risk`. A privacy or money-impacting missed deadline is
launch-blocking until containment; every incident has a severity, named owner,
containment action, evidence class/reference, next deadline, resolution and
closure timestamp. Evidence remains metadata-only and never contains meeting,
card, email or provider payload.

## Runbooks

Required: provider outage/unknown/late success and 24-hour key expiry; no-grace cutoff; payment/refund registry gap; payment/refund receipt observation escalation; manual-merchant-refund observation mismatch; штатное выключение оплаты с сохранением наблюдения; secret rotation; storage reservation/TrackArtifact projection/add-on repair; transient/source terminal/forced purge and missed-SLA incident; source-retention gate reopen/terminal-unknown escalation; fair-use create/restrict/appeal/review/clear with 24-hour escalation; time-credit correction; account close; backup/restore, migration rollback and disk-full. Product runbooks contain no refund calculation, approval or execution step.

## Launch matrix

Production flag defaults off. Release owner collects:

1. продуктовый допуск Free с 250 МБ, пробного срока с 500 МБ,
   безлимитной обработки на платном тарифе с явными границами fair-use,
   действующего [каталога F278](../../278-production-billing/spec.md#requirements-mandatory),
   расчёта доплаты пропорционально оплачиваемому остатку срока и проверок удобства;
2. unit-economics/finance/accounting/legal approval of every base/add-on price version, plus approved transcription-source retention/recovery deadline and compliance records;
3. security/RLS/secret/analytics/privacy and abuse review;
4. automated test-shop matrix, accessibility and FR-081 reference-fidelity/independent-code/asset-rights evidence;
5. Docker configuration, billing-ledger backup/restore, migration rollback, disk-full fail-closed behavior, health, monitoring and a test of the standard payment shutdown with provider observation kept active;
6. real-shop base payment and only approved/enabled add-on payment → GET/webhook → unlimited/storage entitlement → payment receipt → manual full and partial refund in YooKassa merchant cabinet outside GRAF → webhook or poll + authoritative refund GET → refund receipt observation → registry reconciliation, with zero GRAF refund mutation calls;
7. support/runbook ownership and closure of global `pilot_blocked` gaps.

Any failure leaves checkout disabled. Payment canary alone is not public-launch approval.
