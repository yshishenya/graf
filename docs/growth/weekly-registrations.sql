-- Read-only calculation on prepared cohort rows and accepted Moscow-week signatures.
-- Input contracts are in registration-reconciliation-2026-11-10.md.
WITH report_window AS (
    SELECT :'window_start'::date AS first_day,
           :'window_end'::date AS end_day,
           :'report_day'::date AS report_day,
           :'window_start'::date::timestamp AT TIME ZONE 'Europe/Moscow' AS starts_at,
           :'window_end'::date::timestamp AT TIME ZONE 'Europe/Moscow' AS ends_at,
           nullif(:'accepted_t0', '')::timestamptz AS t0,
           :'registration_coverage'::text AS registration_coverage
), valid_window AS (
    SELECT w.*, (SELECT bool_and(signature_scope_complete) FROM accepted_m01_signatures)
        AS signature_scope_complete
    FROM report_window w
    WHERE w.end_day - w.first_day = 7 AND w.end_day <= w.report_day
      AND w.t0 IS NOT NULL
      AND w.registration_coverage IN ('complete', 'partial')
      AND EXISTS (SELECT 1 FROM accepted_m01_signatures)
      AND NOT EXISTS (
          SELECT 1 FROM accepted_m01_signatures s
          WHERE s.window_start IS DISTINCT FROM w.first_day
             OR s.window_end IS DISTINCT FROM w.end_day
             OR s.signature_scope_complete IS NULL
             OR nullif(btrim(s.source), '') IS NULL
             OR nullif(btrim(s.medium), '') IS NULL
             OR nullif(btrim(s.campaign), '') IS NULL
             OR (s.content IS NOT NULL AND btrim(s.content) = '')
      )
      AND NOT EXISTS (
          SELECT FROM registration_cohort GROUP BY account_key
          HAVING account_key IS NULL OR count(*) > 1
      )
      AND NOT EXISTS (SELECT FROM registration_cohort WHERE first_created_at IS NULL)
), classified AS (
    SELECT CASE
               WHEN r.account_class = 'excluded' THEN 'excluded'
               WHEN r.account_class IS DISTINCT FROM 'external_verified' THEN 'status_unknown'
               WHEN r.binding_at_creation IS NOT TRUE THEN 'source_unknown'
               WHEN r.paid_click IS TRUE THEN 'known_other'
               WHEN r.paid_click IS NULL
                 OR nullif(btrim(r.source), '') IS NULL
                 OR nullif(btrim(r.medium), '') IS NULL
                 OR nullif(btrim(r.campaign), '') IS NULL THEN 'source_unknown'
               WHEN r.opening_moscow_day IS NULL
                 OR r.opening_moscow_day < w.first_day
                 OR r.opening_moscow_day >= w.end_day
                 OR r.opening_moscow_day > (r.first_created_at AT TIME ZONE 'Europe/Moscow')::date
                   THEN 'source_unknown'
               WHEN EXISTS (
                   SELECT 1 FROM accepted_m01_signatures s
                   WHERE (s.source, s.medium, s.campaign, s.content)
                         IS NOT DISTINCT FROM (r.source, r.medium, r.campaign, r.content)
               ) THEN 'matched_m01'
               WHEN w.signature_scope_complete THEN 'known_other'
               ELSE 'source_unknown'
           END AS outcome
    FROM registration_cohort r CROSS JOIN valid_window w
    WHERE r.first_created_at >= w.starts_at
      AND r.first_created_at < w.ends_at
      AND r.first_created_at > w.t0
), totals AS (
    SELECT count(*) FILTER (WHERE outcome = 'matched_m01') AS matched_m01,
           count(*) FILTER (WHERE outcome = 'known_other') AS known_other,
           count(*) FILTER (WHERE outcome = 'source_unknown') AS source_unknown,
           count(*) FILTER (WHERE outcome = 'status_unknown') AS status_unknown,
           count(*) FILTER (WHERE outcome = 'excluded') AS excluded
    FROM classified
)
SELECT w.first_day, w.end_day, w.registration_coverage, w.signature_scope_complete, t.*,
       CASE
           WHEN matched_m01 >= 3 THEN 'met'
           WHEN w.registration_coverage = 'complete' AND w.signature_scope_complete
             AND w.t0 <= w.starts_at AND source_unknown = 0 AND status_unknown = 0 THEN 'not_met'
           ELSE 'unknown'
       END AS m02
FROM valid_window w CROSS JOIN totals t;
