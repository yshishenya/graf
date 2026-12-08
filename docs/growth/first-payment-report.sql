-- Read-only calculation on verified customer and charge projections.
WITH report_window AS (
    SELECT nullif(:'accepted_t0', '')::timestamptz AS t0,
           nullif(:'window_start', '')::timestamptz AS starts_at,
           :'window_end'::timestamptz AS ends_at,
           :'refunds_as_of'::timestamptz AS refunds_as_of,
           :'coverage'::text AS coverage
), payments AS (
    SELECT DISTINCT customer_key, payment_key, captured_at, gross_minor, refunded_minor, source_class
    FROM verified_charge_facts
), valid_window AS (
    SELECT w.* FROM report_window w
    WHERE isfinite(w.t0) AND isfinite(w.starts_at) AND isfinite(w.ends_at) AND isfinite(w.refunds_as_of)
      AND w.starts_at < w.ends_at AND w.t0 < w.ends_at AND w.ends_at <= w.refunds_as_of
      AND w.coverage IN ('complete', 'partial')
      AND NOT EXISTS (
          SELECT FROM verified_customers GROUP BY customer_key
          HAVING customer_key IS NULL OR count(*) > 1
      )
      AND NOT EXISTS (
          SELECT FROM payments GROUP BY payment_key
          HAVING payment_key IS NULL OR count(*) > 1
      )
      AND NOT EXISTS (
          SELECT FROM payments p LEFT JOIN verified_customers c USING (customer_key)
          WHERE c.customer_key IS NULL
      )
), first_capture AS (
    SELECT customer_key, min(captured_at) AS paid_at,
           bool_or(captured_at IS NULL OR NOT isfinite(captured_at)) AS time_unknown
    FROM payments
    GROUP BY customer_key
), classified AS (
    SELECT CASE
           WHEN c.customer_class = 'excluded' THEN 'excluded'
           WHEN c.first_account_created_at IS NULL OR NOT isfinite(c.first_account_created_at)
             THEN 'payment_unknown'
           WHEN c.first_account_created_at <= w.t0 THEN 'excluded'
           WHEN c.capture_history_verified IS NOT TRUE OR f.time_unknown IS TRUE THEN 'payment_unknown'
           WHEN f.paid_at IS NULL THEN 'no_payment'
           WHEN f.paid_at < c.first_account_created_at THEN 'payment_unknown'
           WHEN f.paid_at < w.starts_at OR f.paid_at >= w.ends_at THEN 'outside_window'
           WHEN count(p.gross_minor) <> count(*) OR count(p.refunded_minor) <> count(*)
             OR min(p.gross_minor) <= 0 OR min(p.refunded_minor) < 0
             OR bool_or(p.refunded_minor > p.gross_minor) THEN 'payment_unknown'
           WHEN bool_and(p.refunded_minor = p.gross_minor) THEN 'fully_refunded'
           WHEN NOT bool_and(p.refunded_minor < p.gross_minor) THEN 'payment_unknown'
           WHEN c.customer_class IS DISTINCT FROM 'external_verified' THEN 'status_unknown'
           WHEN bool_and(p.source_class IS NOT DISTINCT FROM 'free_verified') THEN 'free_verified'
           WHEN bool_and(p.source_class IS NOT DISTINCT FROM 'known_other') THEN 'known_other'
           ELSE 'source_unknown' END AS outcome
    FROM valid_window w CROSS JOIN verified_customers c
    LEFT JOIN first_capture f USING (customer_key)
    LEFT JOIN payments p ON p.customer_key = c.customer_key AND p.captured_at = f.paid_at
    GROUP BY c.customer_key, c.customer_class, c.first_account_created_at, c.capture_history_verified,
             f.paid_at, f.time_unknown, w.t0, w.starts_at, w.ends_at
), totals AS (
    SELECT count(*) FILTER (WHERE outcome IN ('free_verified', 'known_other', 'source_unknown')) AS new_paying,
           count(*) FILTER (WHERE outcome = 'free_verified') AS free_verified,
           count(*) FILTER (WHERE outcome = 'known_other') AS known_other,
           count(*) FILTER (WHERE outcome = 'source_unknown') AS source_unknown,
           count(*) FILTER (WHERE outcome = 'payment_unknown') AS payment_unknown,
           count(*) FILTER (WHERE outcome = 'status_unknown') AS status_unknown,
           count(*) FILTER (WHERE outcome = 'fully_refunded') AS fully_refunded
    FROM classified
)
SELECT w.t0, w.starts_at, w.ends_at, w.refunds_as_of, w.coverage, t.*,
       CASE WHEN t.new_paying >= 3 THEN 'met'
            WHEN w.coverage = 'complete' AND t.payment_unknown = 0 AND t.status_unknown = 0 THEN 'not_met'
            ELSE 'unknown' END AS ac01,
       CASE WHEN t.free_verified >= 3 THEN 'met'
            WHEN w.coverage = 'complete' AND t.payment_unknown = 0 AND t.status_unknown = 0
              AND t.free_verified + t.source_unknown < 3 THEN 'not_met'
            ELSE 'unknown' END AS ac05
FROM report_window w LEFT JOIN (SELECT totals.* FROM totals CROSS JOIN valid_window) t ON true;
