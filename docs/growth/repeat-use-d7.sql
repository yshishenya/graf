-- Read-only calculation on verified projections in a closed reconciliation database.
WITH report AS (
    SELECT nullif(:'accepted_t0', '')::timestamptz AS t0,
           :'as_of'::timestamptz AS as_of,
           :'cohort_coverage'::text AS cohort_coverage,
           :'repeat_coverage'::text AS repeat_coverage
), verified_cohort AS (
    SELECT r.* FROM report r
    WHERE isfinite(r.t0) AND isfinite(r.as_of) AND r.t0 < r.as_of
      AND r.cohort_coverage IN ('complete', 'partial')
      AND NOT EXISTS (
          SELECT FROM verified_d7_cohort c GROUP BY c.account_key
          HAVING c.account_key IS NULL OR count(*) > 1
      )
      AND NOT EXISTS (
          SELECT FROM verified_d7_cohort c
          WHERE c.activated_at IS NULL OR NOT isfinite(c.activated_at)
      )
), mature AS (
    SELECT c.account_key, c.source, c.activated_at,
           c.activated_at + interval '168 hours' AS repeat_start,
           c.activated_at + interval '336 hours' AS repeat_end
    FROM verified_cohort r JOIN verified_d7_cohort c
      ON c.activated_at > r.t0 AND c.activated_at + interval '336 hours' <= r.as_of
), valid_repeats AS (
    SELECT r.repeat_coverage FROM verified_cohort r
    WHERE r.repeat_coverage IN ('complete', 'partial')
      AND NOT EXISTS (
          SELECT FROM verified_d7_result e
          WHERE e.account_key IS NULL
             OR isfinite(e.recording_accepted_at) IS DISTINCT FROM true
             OR isfinite(e.result_opened_at) IS DISTINCT FROM true
             OR e.recording_accepted_at > e.result_opened_at
      )
), totals AS (
    SELECT count(c.account_key) AS verified_mature_accounts,
           count(c.account_key) FILTER (WHERE nullif(btrim(c.source), '') IS NULL) AS unknown_source_accounts,
           count(c.account_key) FILTER (
               WHERE EXISTS (
                   SELECT FROM verified_d7_result e
                   WHERE v.repeat_coverage IS NOT NULL AND e.account_key = c.account_key
                     AND e.recording_accepted_at > c.activated_at
                     AND e.result_opened_at >= c.repeat_start AND e.result_opened_at < c.repeat_end
               )
           ) AS returning_accounts,
           v.repeat_coverage AS verified_repeat_coverage
    FROM verified_cohort r LEFT JOIN mature c ON true LEFT JOIN valid_repeats v ON true
    GROUP BY v.repeat_coverage
)
SELECT r.t0, r.as_of, r.cohort_coverage, r.repeat_coverage,
       t.verified_mature_accounts, t.unknown_source_accounts,
       CASE WHEN t.verified_repeat_coverage = 'complete' THEN t.returning_accounts
            WHEN t.verified_repeat_coverage = 'partial' THEN nullif(t.returning_accounts, 0)
       END AS verified_returning_accounts,
       CASE WHEN r.cohort_coverage = 'complete'
            THEN round(100.0 * t.unknown_source_accounts / nullif(t.verified_mature_accounts, 0), 2)
       END AS unknown_source_pct,
       CASE WHEN r.cohort_coverage = 'complete' AND t.verified_repeat_coverage = 'complete'
            THEN round(100.0 * t.returning_accounts / nullif(t.verified_mature_accounts, 0), 2)
       END AS d7_pct
FROM report r LEFT JOIN totals t ON true;
