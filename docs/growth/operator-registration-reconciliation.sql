\set ON_ERROR_STOP on
\if :{?excluded_ids}
\else
    \set excluded_ids '{}'
\endif
\if :{?external_ids}
\else
    \set external_ids '{}'
\endif
\if :{?accepted_t0}
\else
    \set accepted_t0 ''
\endif

BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL row_security = on;
SET LOCAL statement_timeout = '15s';
SET LOCAL lock_timeout = '2s';
SET LOCAL TIME ZONE 'UTC';
SET LOCAL search_path = pg_catalog, public;

-- Scope checks follow the T123 operator report, limited to the two relations used below.
SELECT current_database() = :'expected_database'
   AND current_user = 'twobrain_rec_maintenance'
   AND current_user = session_user
   AND EXISTS (SELECT FROM pg_roles WHERE rolname = current_user AND NOT rolsuper AND NOT rolbypassrls)
   AND :'operator_id' ~ '^[A-Za-z0-9_-]{1,64}$'
   AND :'since' ~ '(Z|[+-][0-9]{2}:[0-9]{2})$'
   AND :'until' ~ '(Z|[+-][0-9]{2}:[0-9]{2})$'
   AND (:'accepted_t0' = '' OR :'accepted_t0' ~ '(Z|[+-][0-9]{2}:[0-9]{2})$')
   AND coalesce(nullif(:'accepted_t0', '')::timestamptz < :'until'::timestamptz, true)
   AND :'since'::timestamptz < :'until'::timestamptz
   AND :'until'::timestamptz <= transaction_timestamp() AS connected
\gset
\if :connected
SET LOCAL app.context_kind = 'maintenance';
SET LOCAL app.maintenance_operation = 'operator_diagnostics';
SET LOCAL app.maintenance_actor TO :'operator_id';
SET LOCAL app.maintenance_reason = 'operator_diagnostics';
SET LOCAL app.maintenance_feature_area = 'product_analytics';

WITH expected(name, policy, digest) AS (
    VALUES
        ('user_identities', 'user_identities_select_isolation',
         'f85032c56e421adfc1769ab23d4839bf948d9994d4a9f88bca2869756d12ef33'),
        ('client_acquisition_attributes', NULL, NULL)
)
-- PostgreSQL checks the SELECT on auth_sessions referenced by the identity policy.
SELECT coalesce(public.rec_maintenance_allowed()
    AND has_table_privilege(to_regclass('public.auth_sessions'), 'SELECT')
    AND bool_and(coalesce(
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
    SELECT :'since'::timestamptz AS since, :'until'::timestamptz AS until,
           nullif(:'accepted_t0', '')::timestamptz AS t0
), lineage(account_id, member_id, created_at) AS (
    SELECT id, id, created_at FROM public.user_identities WHERE merged_into_user_id IS NULL
    UNION ALL
    SELECT l.account_id, u.id, u.created_at
    FROM lineage l JOIN public.user_identities u ON u.merged_into_user_id = l.member_id
), cohort AS (
    SELECT account_id,
           CASE
               WHEN bool_or(member_id = ANY (:'excluded_ids'::uuid[])) THEN 'excluded'
               WHEN bool_or(member_id = ANY (:'external_ids'::uuid[])) THEN 'external_verified'
               ELSE 'status_unknown'
           END AS account_class
    FROM lineage CROSS JOIN bounds b
    GROUP BY account_id, b.since, b.until, b.t0
    HAVING min(created_at) >= b.since AND min(created_at) < b.until
       AND (b.t0 IS NULL OR min(created_at) > b.t0)
), counts AS (
    SELECT classes.account_class, count(c.account_id) AS accounts,
           count(a.account_id) AS source_on_current_account,
           count(c.account_id) - count(a.account_id) AS source_unknown
    FROM (VALUES ('excluded'), ('external_verified'), ('status_unknown')) AS classes(account_class)
    CROSS JOIN bounds b
    LEFT JOIN cohort c USING (account_class)
    LEFT JOIN public.client_acquisition_attributes a ON a.account_id = c.account_id
       AND a.attribution_confidence = 'linked' AND nullif(btrim(a.source), '') IS NOT NULL
       AND a.captured_at < b.until
    GROUP BY classes.account_class
)
SELECT CASE WHEN (SELECT count(*) FROM lineage) = (SELECT count(*) FROM public.user_identities)
                AND NOT EXISTS (SELECT FROM lineage WHERE created_at IS NULL)
    THEN jsonb_build_object('status', 'measured', 'since', b.since, 'until', b.until,
                           'accepted_t0', b.t0, 'snapshot_utc', transaction_timestamp(),
                           'counts', (SELECT jsonb_agg(to_jsonb(counts) ORDER BY account_class) FROM counts))
    ELSE '{"status":"unavailable"}'::jsonb END
FROM bounds b;
\else
SELECT '{"status":"unavailable"}'::jsonb;
\endif
ROLLBACK;
