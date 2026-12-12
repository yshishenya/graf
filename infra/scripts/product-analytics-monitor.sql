BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '15s';
SET LOCAL lock_timeout = '2s';
SET LOCAL row_security = on;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL search_path = pg_catalog, public;

SELECT current_database() = :'expected_database'
   AND current_user = 'twobrain_rec_maintenance'
   AND current_user = session_user
   AND EXISTS (SELECT FROM pg_roles WHERE rolname = current_user AND NOT rolsuper AND NOT rolbypassrls)
   AND :'since'::date < :'until'::date
   AND :'until'::date <= current_date AS connected
\gset
\if :connected
SET LOCAL app.context_kind = 'maintenance';
SET LOCAL app.maintenance_operation = 'operator_diagnostics';
SET LOCAL app.maintenance_actor TO :'operator_id';
SET LOCAL app.maintenance_reason = 'operator_diagnostics';
SET LOCAL app.maintenance_feature_area = 'product_analytics';

-- Whole-table coverage for the reviewed PostgreSQL 17 policy definitions.
-- Drift or any additional restrictive SELECT policy must fail closed.
WITH expected(name, policy, digest) AS (
    VALUES
      ('user_identities', 'user_identities_select_isolation',
       'f85032c56e421adfc1769ab23d4839bf948d9994d4a9f88bca2869756d12ef33'),
      ('meetings', 'meetings_tenant_isolation',
       'a917fba95d43f11fdf499c93525026f3e1fa1ecfd2811a0e6e75a5c37d8fecaa'),
      ('product_activation_milestones', 'activation_account_isolation',
       '1481f265538137e5ca6746ab8e1c5073ab8cb15db6eb2af072ca5f6e139fcaad'),
      ('client_acquisition_attributes', NULL, NULL)
)
SELECT COALESCE(public.rec_maintenance_allowed() AND bool_and(COALESCE(
    c.relkind = 'r' AND has_table_privilege(c.oid, 'SELECT') AND
    CASE WHEN e.policy IS NULL THEN NOT c.relrowsecurity
    ELSE row_security_active(c.oid)
      AND EXISTS (
          SELECT FROM pg_policies p
          WHERE p.schemaname = 'public' AND p.tablename = e.name
            AND p.policyname = e.policy AND p.permissive = 'PERMISSIVE'
            AND p.cmd IN ('SELECT', 'ALL') AND p.roles = ARRAY['public']::name[]
            AND encode(sha256(convert_to(p.qual, 'UTF8')), 'hex') = e.digest
      )
      AND NOT EXISTS (
          SELECT FROM pg_policies p
          WHERE p.schemaname = 'public' AND p.tablename = e.name
            AND p.permissive = 'RESTRICTIVE' AND p.cmd IN ('SELECT', 'ALL')
      )
    END, false)), false) AS full_scope
FROM expected e
LEFT JOIN pg_class c ON c.oid = to_regclass('public.' || e.name)
\gset
\else
\set full_scope false
\endif

\if :full_scope
WITH RECURSIVE bounds AS (
    SELECT :'since'::date AS since, :'until'::date AS until
), lineage(account_id, member_id, created_at, smoke) AS (
    SELECT id, id, created_at, display_name IS NOT DISTINCT FROM 'Internal Smoke User'
    FROM public.user_identities WHERE merged_into_user_id IS NULL
    UNION ALL
    SELECT l.account_id, u.id, u.created_at,
           u.display_name IS NOT DISTINCT FROM 'Internal Smoke User'
    FROM lineage l JOIN public.user_identities u ON u.merged_into_user_id = l.member_id
), accounts AS (
    SELECT l.account_id, min(l.created_at) AS first_created_at, bool_or(l.smoke) AS smoke
    FROM lineage l
    JOIN public.user_identities root ON root.id = l.account_id AND root.status = 'active'
    GROUP BY l.account_id
), scopes(scope, include_known_smoke) AS (
    VALUES ('all_active', true), ('without_known_smoke', false)
), scoped_accounts AS (
    SELECT s.scope, a.*
    FROM scopes s JOIN accounts a ON s.include_known_smoke OR NOT a.smoke
), registered AS (
    SELECT a.*
    FROM scoped_accounts a CROSS JOIN bounds b
    WHERE a.first_created_at >= b.since AND a.first_created_at < b.until
), retained AS (
    SELECT l.account_id, m.created_at,
           CASE WHEN m.processing_status IN (
                'not_submitted','pending_processing','starting','workflow_started','submitting','submitted',
                'polling','waiting_retry','blocked_unknown','importing','processed','blocked',
                'failed_retryable','failed_terminal','canceled'
           ) THEN m.processing_status ELSE 'unknown' END AS state
    FROM public.meetings m JOIN lineage l ON l.member_id = m.created_by_user_id CROSS JOIN bounds b
    WHERE m.deleted_at IS NULL AND m.deletion_state = 'none'
      AND m.created_at >= b.since AND m.created_at < b.until
), activity AS (
    SELECT a.scope, a.account_id, count(*) AS meetings,
           count(*) FILTER (WHERE r.state = 'processed') AS processed
    FROM scoped_accounts a JOIN retained r USING (account_id)
    GROUP BY a.scope, a.account_id
), processing AS (
    SELECT a.scope, r.state, count(*) AS total
    FROM scoped_accounts a JOIN retained r USING (account_id)
    GROUP BY a.scope, r.state
), attribution AS (
    SELECT a.scope,
           CASE WHEN r.account_id IS NULL THEN 'missing'
                WHEN r.attribution_confidence IN ('linked', 'weak') THEN r.attribution_confidence
                ELSE 'unknown' END AS state,
           count(*) AS total
    FROM registered a LEFT JOIN public.client_acquisition_attributes r USING (account_id)
    GROUP BY a.scope, 2
), milestones AS (
    SELECT a.scope, m.event_name, m.posthog_state, m.yandex_state
    FROM scoped_accounts a JOIN lineage l ON l.account_id = a.account_id
    JOIN public.product_activation_milestones m ON l.member_id = m.account_id CROSS JOIN bounds b
    WHERE m.accepted_at >= b.since AND m.accepted_at < b.until
), measurement AS (
    SELECT m.scope, v.kind, v.state, count(*) AS total
    FROM milestones m
    CROSS JOIN LATERAL (VALUES ('local', m.event_name), ('posthog', m.posthog_state), ('yandex', m.yandex_state)) v(kind, state)
    WHERE v.state IN (
        'desktop_account_connected','desktop_autorecord_enabled','first_recording_completed',
        'first_result_viewed','first_value_session_completed','not_requested','pending','pre_send_retry',
        'dispatching','submitted','ambiguous','confirmed','cancelled','rejected'
    )
    GROUP BY m.scope, v.kind, v.state
), maturity AS (
    SELECT a.scope, date_trunc('week', a.first_created_at)::date AS week, ages.end_day,
           a.first_created_at + make_interval(days => ages.end_day) <= b.until AS mature,
           EXISTS (
               SELECT FROM retained r
               WHERE r.account_id = a.account_id AND r.state = 'processed'
                 AND r.created_at >= a.first_created_at + make_interval(days => ages.end_day - 7)
                 AND r.created_at < a.first_created_at + make_interval(days => ages.end_day)
           ) AS retained
    FROM registered a CROSS JOIN bounds b CROSS JOIN (VALUES (7),(14),(21),(28)) ages(end_day)
), cohorts AS (
    SELECT scope, week, end_day, count(*) FILTER (WHERE mature) AS eligible,
           count(*) FILTER (WHERE mature AND retained) AS returned
    FROM maturity GROUP BY scope, week, end_day
), groups AS (
    SELECT s.scope, jsonb_build_object(
        'active_accounts', (SELECT count(*) FROM scoped_accounts a WHERE a.scope = s.scope),
        'new_accounts', (SELECT count(*) FROM registered a WHERE a.scope = s.scope),
        'accounts_with_meetings', (SELECT count(*) FROM activity a WHERE a.scope = s.scope),
        'accounts_with_processed', (SELECT count(*) FROM activity a WHERE a.scope = s.scope AND a.processed > 0),
        'meetings', (SELECT coalesce(sum(a.meetings), 0)::bigint FROM activity a WHERE a.scope = s.scope),
        'processing', (SELECT coalesce(jsonb_object_agg(state, total), '{}') FROM processing p WHERE p.scope = s.scope),
        'attribution', (SELECT coalesce(jsonb_object_agg(state, total), '{}') FROM attribution a WHERE a.scope = s.scope),
        'milestones', (SELECT coalesce(jsonb_object_agg(state, total), '{}') FROM measurement m WHERE m.scope = s.scope AND kind = 'local'),
        'posthog', (SELECT coalesce(jsonb_object_agg(state, total), '{}') FROM measurement m WHERE m.scope = s.scope AND kind = 'posthog'),
        'yandex', (SELECT coalesce(jsonb_object_agg(state, total), '{}') FROM measurement m WHERE m.scope = s.scope AND kind = 'yandex'),
        'cohorts', (SELECT coalesce(jsonb_agg(jsonb_build_object(
            'week', week, 'end_day', end_day, 'eligible', eligible, 'returned', returned
            ) ORDER BY week, end_day), '[]') FROM cohorts c WHERE c.scope = s.scope)
    ) AS aggregates FROM scopes s
)
SELECT CASE WHEN (SELECT count(*) FROM lineage) = (SELECT count(*) FROM public.user_identities)
    THEN jsonb_build_object('status', 'measured', 'since', b.since, 'until', b.until,
                           'snapshot_utc', transaction_timestamp(),
                           'scopes', (SELECT jsonb_object_agg(scope, aggregates) FROM groups))
    ELSE '{"status":"unavailable"}'::jsonb END
FROM bounds b;
\else
SELECT '{"status":"unavailable"}'::jsonb;
\endif
ROLLBACK;
