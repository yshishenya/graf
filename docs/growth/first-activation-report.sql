-- Read-only calculation on prepared, verified projections in the reconciliation database.
WITH report_window AS (
    SELECT nullif(:'accepted_t0', '')::timestamptz AS t0,
           :'until'::timestamptz AS ends_at,
           :'cohort_coverage'::text AS cohort_coverage,
           :'activation_coverage'::text AS activation_coverage,
           :'feedback_coverage'::text AS feedback_coverage
), valid_window AS (
    SELECT w.* FROM report_window w
    WHERE isfinite(w.t0) AND isfinite(w.ends_at) AND w.t0 < w.ends_at
      AND w.cohort_coverage IN ('complete', 'partial')
      AND w.activation_coverage IN ('complete', 'partial')
      AND NOT EXISTS (
          SELECT FROM registration_cohort GROUP BY account_key
          HAVING account_key IS NULL OR count(*) > 1
      )
      AND NOT EXISTS (
          SELECT FROM registration_cohort WHERE first_created_at IS NULL OR NOT isfinite(first_created_at)
      )
), first_decisions AS (
    SELECT r.account_key, r.account_class, r.binding_at_creation, r.paid_click, r.source,
           min(a.accepted_at) AS first_value_at
    FROM valid_window w
    JOIN registration_cohort r ON r.first_created_at > w.t0 AND r.first_created_at < w.ends_at
    JOIN trusted_first_value a ON a.account_key = r.account_key
      AND a.period_started_at = w.t0
      AND a.accepted_at >= r.first_created_at AND a.accepted_at < w.ends_at
    GROUP BY r.account_key, r.account_class, r.binding_at_creation, r.paid_click, r.source
), classified AS (
    SELECT a.*,
           CASE WHEN a.account_class = 'excluded' THEN 'excluded'
                WHEN a.account_class IS DISTINCT FROM 'external_verified' THEN 'status_unknown'
                WHEN a.binding_at_creation IS NOT TRUE THEN 'source_unknown'
                WHEN a.paid_click IS TRUE THEN 'paid'
                WHEN a.paid_click IS FALSE AND nullif(btrim(a.source), '') IS NOT NULL THEN 'free'
                ELSE 'source_unknown' END AS origin
    FROM first_decisions a
), by_source AS (
    SELECT a.source, count(*) AS activated_accounts
    FROM classified a
    WHERE a.origin = 'free'
    GROUP BY a.source
), totals AS (
    SELECT count(*) FILTER (WHERE a.origin = 'free') AS free_activations,
           count(*) FILTER (WHERE a.origin = 'paid') AS paid_activations,
           count(*) FILTER (WHERE a.origin = 'source_unknown') AS unknown_source_activations,
           count(*) FILTER (WHERE a.origin = 'status_unknown') AS unknown_external_status,
           count(*) FILTER (WHERE a.origin = 'excluded') AS excluded_activations,
           CASE WHEN w.feedback_coverage IN ('complete', 'partial') THEN count(*) FILTER (
               WHERE a.origin = 'free' AND EXISTS (
                   SELECT FROM verified_feedback f
                   WHERE f.account_key = a.account_key AND f.observed_at >= a.first_value_at
                     AND f.observed_at < w.ends_at
               )
           ) END AS feedback_cases
    FROM valid_window w LEFT JOIN classified a ON true
    GROUP BY w.feedback_coverage
)
SELECT w.t0, w.ends_at, w.cohort_coverage, w.activation_coverage, w.feedback_coverage, t.*,
       CASE WHEN t.free_activations IS NOT NULL THEN coalesce(
           (SELECT jsonb_agg(to_jsonb(s) ORDER BY s.source) FROM by_source s), '[]'::jsonb)
       END AS source_activation_evidence,
       CASE WHEN t.free_activations >= 10 AND t.feedback_cases >= 3 THEN 'met'
            WHEN w.cohort_coverage = 'complete' AND w.activation_coverage = 'complete'
              AND w.feedback_coverage = 'complete' AND t.unknown_source_activations = 0
              AND t.unknown_external_status = 0 THEN 'not_met'
            ELSE 'unknown' END AS ac04
FROM report_window w LEFT JOIN totals t ON true;
