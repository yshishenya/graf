-- Combine only evidence already verified by each scope's report; do not query product tables.
WITH checkpoint AS (
    SELECT nullif(:'accepted_t0', '')::timestamptz AS t0,
           :'week_start'::date::timestamp AT TIME ZONE 'Europe/Moscow' AS week_start,
           (:'week_start'::date + 7)::timestamp AT TIME ZONE 'Europe/Moscow' AS week_end,
           (:'report_day'::date - 28)::timestamp AT TIME ZONE 'Europe/Moscow' AS rolling_start,
           :'report_day'::date::timestamp AT TIME ZONE 'Europe/Moscow' AS report_end,
           :'report_as_of'::timestamptz AS report_as_of
), expected AS (
    SELECT c.*, k.criterion, k.starts_at, k.ends_at, k.requires_t0
    FROM checkpoint c CROSS JOIN LATERAL (VALUES
        ('m01', c.week_start, c.week_end, false),
        ('m02', c.week_start, c.week_end, true),
        ('m03_visits', c.rolling_start, c.report_end, false),
        ('m03_registrations', c.rolling_start, c.report_end, true),
        ('ac01', c.t0, c.report_end, true),
        ('ac02', c.rolling_start, c.report_end, false),
        ('ac03', c.rolling_start, c.report_end, false),
        ('ac04', c.t0, c.report_end, true),
        ('ac05', c.t0, c.report_end, true),
        ('ac06', c.t0, c.report_end, true)
    ) AS k(criterion, starts_at, ends_at, requires_t0)
), matched AS (
    SELECT DISTINCT e.criterion, v.observed_at, v.evidence_ref, v.result, v.metrics
    FROM expected e JOIN verified_criterion_results v USING (criterion)
    WHERE isfinite(e.starts_at) AND isfinite(e.ends_at) AND e.starts_at < e.ends_at
      AND isfinite(e.report_as_of) AND e.ends_at <= e.report_end AND e.report_end <= e.report_as_of
      AND v.starts_at = e.starts_at AND v.ends_at = e.ends_at
      AND v.observed_at >= e.ends_at AND v.observed_at <= e.report_as_of
      AND (NOT e.requires_t0 OR (isfinite(e.t0) AND e.t0 < e.ends_at AND v.accepted_t0 = e.t0))
      AND v.result IN ('met', 'not_met', 'unknown')
      AND jsonb_typeof(v.metrics) = 'object'
      AND nullif(btrim(v.evidence_ref), '') IS NOT NULL
), unambiguous AS (
    SELECT m.* FROM matched m
    JOIN (SELECT criterion FROM matched GROUP BY criterion HAVING count(*) = 1) k USING (criterion)
), sections AS (
    SELECT e.criterion, e.starts_at, e.ends_at, u.observed_at, u.evidence_ref,
           coalesce(u.result, 'unknown') AS result, u.metrics
    FROM expected e LEFT JOIN unambiguous u ON u.criterion = e.criterion
      AND (e.criterion <> 'm02' OR EXISTS (
          SELECT FROM unambiguous m01 WHERE m01.criterion = 'm01' AND m01.result = 'met'
            AND m01.evidence_ref = u.evidence_ref
      ))
), scale AS (
    SELECT CASE WHEN bool_and(result = 'met') THEN 'met'
                WHEN bool_or(result = 'not_met') THEN 'not_met'
                ELSE 'unknown' END AS result
    FROM sections WHERE criterion IN ('m03_visits', 'm03_registrations', 'ac01', 'ac04')
)
SELECT * FROM sections
UNION ALL
SELECT 'm03', c.rolling_start, c.report_end, NULL, NULL, scale.result, NULL
FROM checkpoint c CROSS JOIN scale
ORDER BY criterion;
