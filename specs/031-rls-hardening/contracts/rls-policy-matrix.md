# Contract: RLS Policy Matrix

## Policy Requirements

All tenant-owned tables from accepted backend slices must be covered by a
PostgreSQL RLS policy or an explicitly documented inherited policy.

Global rules:

- Enable RLS on every covered table.
- Force RLS where table ownership could otherwise bypass policies.
- Missing context denies or returns no rows.
- Same-tenant request/worker context can read or mutate only its own scope.
- Approved maintenance context is fixed, allowlisted, and metadata logged.
- Policies do not expose transcript text, raw audio, secrets, signed URLs, or
  credential paths in errors or evidence.

## Direct Workspace Tables

For `transcript_segments`, migration `0124_transcript_context` evaluates the stable
context functions once per statement using uncorrelated scalar subqueries. The
workspace comparison still runs for each row. Both `USING` and `WITH CHECK` retain
the request/worker restriction and the approved maintenance exception. A prepared
statement must see context changes on the same connection and deny access after
transaction-local settings expire.

Policy shape:

```text
workspace_id = current_workspace_id()
OR approved_maintenance_context(operation)
```

Tables:

- `workspaces`
- `workspace_memberships`
- `registered_devices`
- `workspace_auth_policies`
- `auth_sessions`
- `workspace_provider_link_states`
- `auth_callback_states`
- `auth_audit_events`
- `auth_rate_limit_buckets`
- `workspace_consent_copy`
- `meetings`
- `media_revisions`
- `upload_sessions`
- `temporary_upload_objects`
- `track_artifacts`
- `manifest_snapshots`
- `ingest_audit_events`
- `processing_placeholders`
- `processing_workflows`
- `mediascribe_jobs`
- `processing_results`
- `transcript_segments`
- `diarization_segments`
- `processing_audit_events`
- `processing_dependency_states`
- `meeting_share_grants`
- `meeting_artifact_policies`
- `meeting_egress_audit_events`
- `export_packages`
- `meeting_deletion_requests`
- `meeting_deletion_artifact_states`
- `meeting_deletion_reports`
- `retention_policy_snapshots`
- `local_purge_tasks`
- `meeting_lifecycle_audit_events`
- `dispatch_intents`
- `meeting_deletion_fences`
- `meeting_purge_journal`
- `meeting_outcome_sets`
- `meeting_outcome_items`
- `meeting_outcome_generation_attempts`
- `meeting_summary_slots`
- `summary_templates`
- `generation_calls`
- `meeting_share_invitations`
- `meeting_share_rate_limit_buckets`
- `calendar_sources`
- `calendar_credential_envelopes`
- `external_calendars`
- `calendar_event_snapshots`
- `calendar_participants`
- `conference_link_candidates`
- `recording_calendar_match_attempts`
- `recording_calendar_context_links`
- `calendar_reminder_states`
- `calendar_settings_preferences`
- `calendar_audit_events`
- `support_incidents`
- `workspace_join_offers`
- `workspace_quota_policies`
- `workspace_usage_daily`
- `user_usage_daily`
- `admin_audit_events`
- `meeting_target_registry_versions`
- `meeting_detection_telemetry_batches`
- `meeting_detection_target_health_rollups`
- `meeting_detection_candidates`
- `meeting_detection_review_actions`
- `meeting_detection_non_target_rules`
- `meeting_detection_telemetry_rate_limit_buckets`
- `playback_normalization_jobs`
- `playback_normalization_attempts`
- `playback_backfill_runs`
- `meeting_speaker_names`
- `account_merge_intents` (также точный proof-bound контекст `account_merge` из `0076_account_linking_rls`)
- `account_merge_journals` (также точный proof-bound контекст `account_merge` из `0076_account_linking_rls`)
- `meeting_comments`
- `meeting_comment_mentions`
- `meeting_comment_reactions`
- `recording_origin_cancellations` (владелец: неизменяемые `SELECT`/`INSERT`, без `UPDATE`/`DELETE`)
- `published_meeting_summaries`
- `summary_delivery_batches`
- `summary_recipient_deliveries`
- `summary_email_suppressions`
- `summary_sharing_preferences`
- `summary_auto_send_rules`
- `summary_auto_send_exceptions`
- `global_meeting_detection_candidates` (`request`/`worker` чтение и запись, `DELETE` только при `rec_maintenance_allowed()`)
- `global_meeting_detection_candidate_reporters`

## Billing And Account Tables

Billing and account tables added after the original RLS baseline remain in the
same authoritative production inventory:

- `workspace_subscriptions`
- `trial_activations`
- `billing_operations`
- `billing_invoices`
- `billing_payment_methods`
- `billing_entitlement_grants`
- `observed_provider_refunds`
- `free_usage_windows`
- `usage_reservations`
- `usage_ledger_entries`
- `storage_reservations`
- `time_credit_ledger_entries`
- `billing_audit_events`
- `billing_notification_deliveries`
- `billing_webhook_events`
- `referral_links`
- `referral_attributions`
- `fair_use_reviews`
- `promotion_redemptions`
- `account_closure_requests`

`billing_notification_preferences` is user-scoped and permits only the current
user or approved maintenance context. `billing_webhook_events` has an explicit
auth-public workspace binding policy. Their rows are still included in
`RLS_COVERED_TABLES` and must be enabled and forced in production.

`fair_use_reviews` is metadata-only. The affected user (or the selected
workspace owner) may read their scoped review, while worker/maintenance
contexts create and resolve review rows. Affected users may only submit the
CSRF-protected appeal transition; evidence references and meeting content never
cross this policy boundary.

Controlled global tables are also covered:

- `billing_plan_versions`
- `promotion_campaigns`

(`billing_launch_gates` was removed by Feature 199 / migration `0079_remove_billing_launch_gates`.)

They permit only the documented request/worker or approved maintenance
contexts; they never provide an end-user mutation path for provider secrets or
raw payloads.

`generation_calls` deliberately has no request-context policy. It is visible to
the matching workspace worker and approved maintenance contexts only, so the
retained plaintext model-call ledger cannot become an end-user data surface.

## Notification Inbox

`server_notifications` uses forced RLS from `0086_notification_inbox`.
The recipient can select and update their own notifications. Creation and
removal require the current workspace and either its worker context or the
meeting owner; the same producer predicate also allows select/update.
Approved maintenance uses `rec_maintenance_allowed()`. The application further
filters recipient, workspace and current meeting access before rendering.
The table stores metadata only; notification text is rendered from authorized
current state. Missing context does not grant recipient or producer access.

## Maintenance-Only Global Tables

Policy shape:

```text
approved_maintenance_context(operation)
```

Tables:

- `prompt_optimization_runs`
- `prompt_optimization_call_ledger`

These optimizer tables are global operator data, not tenant-owned data. Request
and worker contexts receive no rows; only an approved maintenance context can
read or mutate them.

`billing_registry_imports` and `billing_registry_gaps` are separate global
maintenance-only registry tables from `0107_billing_registry`, with RLS enabled
and forced. Both require `session_user = current_user = twobrain_rec_maintenance`,
`row_security = on`, `rec_context_kind() = maintenance`,
`rec_maintenance_allowed()`, operation `billing_reconciliation` and feature area
`billing`. Ordinary request and worker contexts have no access. The maintenance
role receives SELECT/INSERT/UPDATE, not DELETE. History triggers reject updates
to import receipts and deletion from either table; gap updates preserve their
immutable fields and require an accepted receipt to resolve a gap. Downgrade is
blocked while registry history exists.

`billing_reconciliation_observations` is a separate global maintenance-only
append-only table from `0109_reconciliation_observations`, with RLS enabled
and forced. Its policy requires `session_user = current_user =
twobrain_rec_maintenance`, `row_security = on`, maintenance context,
`rec_maintenance_allowed()`, operation `billing_reconciliation` and feature area
`billing`. Ordinary request and worker contexts have no access. The maintenance
role receives only SELECT/INSERT; UPDATE/DELETE are not granted and the history
trigger rejects both operations. Downgrade is blocked while observations exist.

`billing_receipt_identities` uses the same exact maintenance role and
billing reconciliation context with forced RLS. Only SELECT and INSERT are
permitted. The technical identity is removed by the invoice foreign key when
the invoice is deleted; ordinary roles cannot read or write this table.

`billing_receipt_observation_deltas` stores only anonymous additive totals under
forced RLS. The exact billing reconciliation maintenance session receives
SELECT only. An invoice trigger appends deltas as the dedicated NOLOGIN
writer; runtime roles cannot assume that role or execute the trigger function.
The source survives invoice deletion and blocks downgrade while nonempty.

`workspace_invitations` and `admin_audit_events` use the direct workspace policy
for normal request and worker contexts, and additionally allow `auth_bootstrap` only when
`workspace_id = current_workspace_id()` and the bootstrap workspace belongs to
the current organization. This lets provider callback completion find matching
pending invitations and write the metadata-only completion audit event without
exposing quota, usage, or other admin tables to auth bootstrap contexts.

Feature 099 keeps its two scheduler operations out of the historical global
maintenance predicate. `playback_normalization_inventory` and
`playback_normalization_dispatch` receive normalization-specific `FOR SELECT`
policies only on `playback_normalization_jobs` and `playback_backfill_runs`.
`playback_normalization_attempts`, scheduler DML, and every content/artifact
operation require the exact request/worker workspace predicate, apart from
the narrow F140 published no-archive SELECT policy documented below.

The deployment-global GEPA optimizer uses the separate
`prompt_optimization` maintenance operation. It is accepted only through the
`twobrain_rec_maintenance` role and the exact transaction-local maintenance
context; ordinary recording workers never mount that role's password.

## Storage Notification Maintenance

`storage_notification_states` belongs to its workspace with ON DELETE CASCADE;
account finalization also deletes it explicitly before fanout. FORCE RLS requires
exact session_user=current_user=twobrain_rec_maintenance, row_security=on,
maintenance context, rec_maintenance_allowed and billing_reconciliation.
SELECT/INSERT/UPDATE require feature_area=billing; SELECT/DELETE are also
available in the existing feature_area=account finalizer. Billing cannot DELETE,
account cannot INSERT/UPDATE. `storage_notification_scan` is one system-owned
cursor with the same billing predicate and SELECT/INSERT/UPDATE only.
Request, ordinary worker, app/media, missing/wrong context and SET ROLE from
another login are denied. Repeated runtime bootstrap preserves minimal grants.
Only safe counts/error classes/timestamps enter the cursor summary. Nonempty
tables block downgrade to preserve generations and outbox deduplication.

## Inherited Workspace Tables

Policy shape:

```text
EXISTS parent row visible to current context
OR approved_maintenance_context(operation)
```

Tables:

- `upload_parts` through `upload_sessions`.
- `auth_session_device_bindings` through `auth_sessions` and
  `registered_devices`.
- `external_identities` through `user_identities` plus workspace membership.
- `meeting_target_registry_entries` through `meeting_target_registry_versions`.

## Organization Tables

Policy shape:

```text
organization_id = current_organization_id()
AND membership or approved organization role exists
OR approved_maintenance_context(operation)
```

Tables:

- `organizations`
- `user_identities`

## Mutation Rules

- Insert policies must require new rows to match current tenant context.
- Update policies must require both existing row visibility and new row scope to
  remain within current tenant context.
- Delete policies must require current tenant context or approved maintenance
  context.
- Cross-tenant write/delete probes must fail in 100% of validation runs.

## Coverage Evidence

Implementation must produce a coverage matrix that lists every accepted
tenant-owned table and one of:

- direct workspace policy applied;
- inherited workspace policy applied;
- organization policy applied;
- maintenance-only policy applied;
- explicitly not tenant-owned with rationale.

No current tenant-owned backend table may be left unclassified.

## F140: опубликованный no-archive после очистки

Миграция0112 добавляет только SELECT policy для `playback_normalization_jobs`:
точные session_user=current_user=`twobrain_rec_maintenance`, row_security=on,
maintenance operation=`billing_reconciliation`, feature_area=`billing`,
rec_maintenance_allowed; ready_at и canonical_track_artifact_id непусты,
есть finalized UploadSession archive_audio=false в той же workspace/meeting/revision.
Это историческое подтверждение для quota ranking; новых INSERT/UPDATE/DELETE,
прав другого maintenance context или доступа вне прежнего tenant scope нет.
FORCE RLS сохраняется; downgrade0112 удаляет только добавленную policy.

## F308: доступ ИИ-агентов

Миграция 0123 включает и принудительно применяет RLS для четырёх таблиц:

- `agent_oauth_clients` — чтение и регистрация только по точному идентификатору
  программы (`agent_access_lookup`), обновление кеша разрешено политикой
  `agent_oauth_clients_cimd_refresh` (миграция 0125) строго для `client_kind = 'cimd'`
  по тому же точному идентификатору, всё остальное — обслуживание;
- `agent_authorization_requests` — только точный запрос (`agent_access_lookup`)
  или обслуживание;
- `agent_connections` — владелец строки в любом пространстве, отключение способа
  входа, объединение учётных записей владельца или обслуживание;
- `agent_secrets` — те же правила и чтение одной строки по точному отпечатку ключа.

Триггеры на `workspace_memberships` отзывают подключения участника, когда участие
перестаёт действовать. Они работают с правами вызывающего, а тот может не видеть
чужие строки. Поэтому триггер на время своего изменения называет участника в
`app.agent_ended_membership`, и две политики `agent_connections_membership_end*`
открывают только его строки, только внутри триггера и только для отзыва.

## F278: покупки хранилища, квоты и бюджет приёмки

Миграция `0100_billing_purchases` включает и принудительно применяет RLS для пяти
таблиц биллинга:

- `billing_storage_price_versions` — глобальный каталог тарифов хранилища:
  чтение в контекстах `request`/`worker` или `maintenance`, запись только при
  `rec_maintenance_allowed()`;
- `billing_storage_entitlement_grants`, `billing_purchase_quotes`,
  `billing_acceptance_budgets`, `billing_acceptance_reservations` — строгая
  изоляция по `workspace_id = rec_current_workspace_id()` в контекстах
  `request`/`worker` либо `rec_maintenance_allowed()`.

## F273: таблицы согласий, вех активации и явно нерегламентируемые RLS таблицы аналитики

Таблицы под принудительным RLS (`ENABLE` + `FORCE ROW LEVEL SECURITY`):

- `product_activation_milestones` (миграция `0106_activation_milestones`) —
  изоляция по `account_id = rec_current_user_id()` в контекстах
  `request`/`worker`/`auth_bootstrap`, либо обслуживание `twobrain_rec_maintenance`
  с разрешённой операцией (`rec_maintenance_allowed()` или
  `activation_milestone_delivery` для `product_analytics`).
- `public_analytics_choices` (миграция `0108_public_consent`) — изоляция по
  точному `consent_digest = rec_setting('app.public_consent_digest')` в
  контексте `public_consent`, либо обслуживание `twobrain_rec_maintenance` с
  операцией `public_consent_control` (`product_analytics`).

Таблицы, явно оставленные без RLS (`RLS_EXPLICIT_UNRESTRICTED_TABLES`):

- `anonymous_page_aggregate_buckets`
- `public_visit_attributions`
- `client_acquisition_attributes`

`product_analytics.restore_replay.check_local_access()` проверяет для этих трёх
таблиц точный инвариант `(relrowsecurity=False, relforcerowsecurity=False,
has_select=True, policy_count=0)` и останавливает восстановление при нарушении.
Включение RLS на них сломает процедуру проверки и восстановления F273; удаление
данных при закрытии аккаунта и отзыве основания выполняется явными процедурами
очистки и контролируется `restore_replay.py`.
