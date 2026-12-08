-- Read-only calculation on prequalified day/source aggregates, not product rows.
-- Inputs and the rules for qualifying the export are in visit-unit-validation-2026-12-07.md.
WITH report_window AS (
    SELECT :'window_start'::date AS first_day,
           :'window_end'::date AS end_day,
           :'report_day'::date AS report_day,
           :'coverage'::text AS coverage
), valid_window AS (
    SELECT *
    FROM report_window w
    WHERE w.coverage IN ('complete', 'partial')
      AND w.end_day - w.first_day = 7
      AND w.end_day <= w.report_day
      AND NOT EXISTS (
          SELECT 1 FROM m01_day_rows r
          WHERE r.visit_day IS NULL OR r.visit_day < w.first_day OR r.visit_day >= w.end_day
             OR r.visits IS NULL OR r.visits < 0
             OR r.qualification IS NULL OR r.qualification NOT IN ('eligible', 'unknown', 'excluded')
             OR r.signature_confirmed IS NULL
             OR (r.qualification = 'eligible' AND nullif(btrim(r.source), '') IS NULL)
             OR (r.signature_confirmed AND (
                 r.qualification <> 'eligible'
                 OR nullif(btrim(r.medium), '') IS NULL
                 OR nullif(btrim(r.campaign), '') IS NULL
                 OR (r.content IS NOT NULL AND btrim(r.content) = '')
             ))
      )
      AND NOT EXISTS (
          SELECT 1 FROM m01_day_rows
          GROUP BY visit_day, qualification, source, medium, campaign, content
          HAVING count(*) > 1
      )
), totals AS (
    SELECT coalesce(sum(visits) FILTER (WHERE qualification = 'eligible'), 0) AS confirmed_visits,
           coalesce(sum(visits) FILTER (WHERE qualification = 'unknown'), 0) AS unknown_visits,
           coalesce(sum(visits) FILTER (WHERE qualification = 'excluded'), 0) AS excluded_visits
    FROM m01_day_rows
), eligible_days AS (
    SELECT visit_day, source, medium, campaign, content, signature_confirmed
    FROM m01_day_rows
    WHERE qualification = 'eligible' AND visits > 0
), repeating AS (
    SELECT source, count(DISTINCT visit_day) AS days
    FROM eligible_days
    GROUP BY source
    HAVING count(DISTINCT visit_day) >= 2
), signatures AS (
    SELECT DISTINCT source, medium, campaign, content
    FROM eligible_days
    WHERE signature_confirmed
)
SELECT w.first_day, w.end_day, w.coverage, t.*,
       coalesce((SELECT jsonb_object_agg(source, days) FROM repeating), '{}'::jsonb) AS repeated_sources,
       CASE
           WHEN confirmed_visits >= 25 AND EXISTS (SELECT 1 FROM repeating) THEN 'met'
           WHEN coverage = 'complete' AND unknown_visits = 0 THEN 'not_met'
           ELSE 'unknown'
       END AS m01,
       CASE
           WHEN confirmed_visits >= 25 AND EXISTS (SELECT 1 FROM repeating)
           THEN coalesce((SELECT jsonb_agg(to_jsonb(s) || jsonb_build_object(
                              'window_start', w.first_day,
                              'window_end', w.end_day,
                              'signature_scope_complete',
                                  w.coverage = 'complete' AND t.unknown_visits = 0 AND NOT EXISTS (
                                      SELECT 1 FROM m01_day_rows r
                                      WHERE r.qualification = 'eligible' AND r.visits > 0
                                        AND NOT r.signature_confirmed
                                  )
                          ) ORDER BY source, medium, campaign, content)
                          FROM signatures s), '[]'::jsonb)
           ELSE '[]'::jsonb
       END AS accepted_m01_signatures,
       coalesce((SELECT jsonb_agg(DISTINCT source ORDER BY source) FROM eligible_days), '[]'::jsonb)
           AS eligible_sources
FROM valid_window w CROSS JOIN totals t;
