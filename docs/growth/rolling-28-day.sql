-- Read-only calculation of M03 and AC02 on the prepared report inputs.
WITH report_window AS (
    SELECT :'window_start'::date AS first_day,
           :'window_end'::date AS end_day,
           :'report_day'::date AS report_day,
           :'window_start'::date::timestamp AT TIME ZONE 'Europe/Moscow' AS starts_at,
           :'window_end'::date::timestamp AT TIME ZONE 'Europe/Moscow' AS ends_at,
           nullif(:'accepted_t0', '')::timestamptz AS t0,
           :'coverage'::text AS visit_coverage,
           :'registration_coverage'::text AS registration_coverage
), valid_window AS (
    SELECT * FROM report_window
    WHERE end_day - first_day = 28 AND end_day <= report_day
), valid_visits AS (
    SELECT w.* FROM valid_window w
    WHERE w.visit_coverage IN ('complete', 'partial')
      AND NOT EXISTS (
          SELECT FROM m01_day_rows r
          WHERE r.visit_day IS NULL OR r.visit_day < w.first_day OR r.visit_day >= w.end_day
             OR r.visits IS NULL OR r.visits < 0
             OR r.qualification IS NULL OR r.qualification NOT IN ('eligible', 'unknown', 'excluded')
             OR (r.qualification = 'eligible' AND nullif(btrim(r.source), '') IS NULL)
      )
      AND NOT EXISTS (
          SELECT FROM m01_day_rows
          GROUP BY visit_day, qualification, source, medium, campaign, content
          HAVING count(*) > 1
      )
), visit_totals AS (
    SELECT v.visit_coverage,
           coalesce(sum(visits) FILTER (WHERE qualification = 'eligible'), 0) AS confirmed_visits,
           coalesce(sum(visits) FILTER (WHERE qualification = 'unknown'), 0) AS unknown_visits,
           coalesce(sum(visits) FILTER (WHERE qualification = 'excluded'), 0) AS excluded_visits
    FROM valid_visits v LEFT JOIN m01_day_rows ON true
    GROUP BY v.visit_coverage
), valid_registrations AS (
    SELECT w.* FROM valid_window w
    WHERE w.registration_coverage IN ('complete', 'partial') AND w.t0 < w.ends_at
      AND NOT EXISTS (
          SELECT FROM registration_cohort GROUP BY account_key
          HAVING account_key IS NULL OR count(*) > 1
      )
      AND NOT EXISTS (SELECT FROM registration_cohort WHERE first_created_at IS NULL)
), registration_totals AS (
    SELECT w.registration_coverage,
           w.t0 <= w.starts_at AND w.registration_coverage = 'complete' AS full_window,
           count(*) FILTER (WHERE r.account_class = 'external_verified') AS external_registrations,
           count(*) FILTER (WHERE r.account_class = 'external_verified' AND r.binding_at_creation IS TRUE
                             AND nullif(btrim(r.source), '') IS NOT NULL
                             AND r.paid_click IS FALSE) AS free_source_registrations,
           count(*) FILTER (WHERE r.account_class = 'external_verified' AND r.binding_at_creation IS TRUE
                             AND r.paid_click IS TRUE) AS paid_source_registrations,
           count(*) FILTER (WHERE r.account_class = 'excluded') AS excluded_registrations,
           count(*) FILTER (WHERE r.account_key IS NOT NULL AND
                             r.account_class IS DISTINCT FROM 'external_verified' AND
                             r.account_class IS DISTINCT FROM 'excluded') AS unknown_external_status
    FROM valid_registrations w LEFT JOIN registration_cohort r
      ON r.first_created_at >= w.starts_at AND r.first_created_at < w.ends_at AND r.first_created_at > w.t0
    GROUP BY w.registration_coverage, w.starts_at, w.t0
)
SELECT w.first_day, w.end_day, w.report_day, v.*, r.*,
       external_registrations - free_source_registrations - paid_source_registrations AS unknown_source_registrations,
       CASE WHEN confirmed_visits >= 300 THEN 'met'
            WHEN v.visit_coverage = 'complete' AND unknown_visits = 0 THEN 'not_met'
            ELSE 'unknown' END AS visit_target,
       CASE WHEN confirmed_visits >= 100 THEN 'met'
            WHEN v.visit_coverage = 'complete' AND unknown_visits = 0 THEN 'not_met'
            ELSE 'unknown' END AS ac02_visit_target,
       CASE WHEN external_registrations >= 20 THEN 'met'
            WHEN full_window AND unknown_external_status = 0 THEN 'not_met'
            ELSE 'unknown' END AS external_registration_target
FROM valid_window w LEFT JOIN visit_totals v ON true LEFT JOIN registration_totals r ON true;
