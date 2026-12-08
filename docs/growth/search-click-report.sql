-- Read-only AC03 projection on verified search snapshots and disclosed query rows.
WITH report_window AS (
    SELECT (:'report_day'::date - 28)::timestamp AT TIME ZONE 'Europe/Moscow' AS starts_at,
           :'report_day'::date::timestamp AT TIME ZONE 'Europe/Moscow' AS ends_at,
           :'report_as_of'::timestamptz AS observed_at
), requested(engine) AS (VALUES ('google'), ('yandex')),
snapshots AS (
    SELECT DISTINCT s.engine, s.snapshot_key, s.starts_at, s.ends_at, s.read_at,
                    s.total_clicks, s.total_comparable, s.scope_verified, s.queries_read
    FROM verified_search_snapshots s JOIN requested USING (engine)
), unique_snapshots AS (
    SELECT s.* FROM snapshots s
    JOIN (SELECT engine FROM snapshots GROUP BY engine HAVING count(*) = 1) u USING (engine)
), queries AS (
    SELECT DISTINCT engine, snapshot_key, query_key, query_class, clicks
    FROM disclosed_search_queries
), counts AS (
    SELECT engine, snapshot_key, sum(clicks) AS disclosed,
           sum(clicks) FILTER (WHERE query_class = 'nonbrand') AS nonbrand,
           sum(clicks) FILTER (WHERE query_class = 'brand') AS brand,
           sum(clicks) FILTER (WHERE query_class IS DISTINCT FROM 'nonbrand'
                                 AND query_class IS DISTINCT FROM 'brand') AS ambiguous,
           count(*) = count(DISTINCT query_key) AND count(*) = count(clicks)
             AND min(clicks) >= 0 AS valid
    FROM queries GROUP BY engine, snapshot_key
), usable AS (
    SELECT s.engine, s.starts_at, s.ends_at, s.read_at, s.total_clicks,
           coalesce(c.nonbrand, 0) AS nonbrand,
           coalesce(c.brand, 0) AS brand,
           coalesce(c.ambiguous, 0) AS ambiguous,
           CASE WHEN s.total_comparable THEN s.total_clicks - coalesce(c.disclosed, 0) END AS unclassified_remainder,
           CASE WHEN s.total_comparable AND s.starts_at = w.starts_at AND s.ends_at = w.ends_at
                THEN s.total_clicks - coalesce(c.brand, 0) END AS nonbrand_upper_bound
    FROM report_window w CROSS JOIN unique_snapshots s
    LEFT JOIN counts c ON (c.engine, c.snapshot_key) = (s.engine, s.snapshot_key)
    WHERE isfinite(w.starts_at) AND isfinite(w.ends_at) AND isfinite(w.observed_at)
      AND w.ends_at <= w.observed_at
      AND s.scope_verified IS TRUE AND s.queries_read IS TRUE
      AND nullif(btrim(s.snapshot_key), '') IS NOT NULL AND coalesce(c.valid, true)
      AND s.starts_at >= w.starts_at AND s.ends_at <= w.ends_at AND s.starts_at < s.ends_at
      AND s.read_at >= s.ends_at AND s.read_at <= w.observed_at
      AND (s.total_clicks IS NULL OR s.total_clicks >= 0)
      AND (s.total_comparable IS NOT TRUE OR s.total_clicks IS NULL
           OR s.total_clicks >= coalesce(c.disclosed, 0))
), by_engine AS (
    SELECT r.engine, CASE WHEN u.engine IS NULL THEN 'unavailable' ELSE 'lower_bound' END AS state,
           u.starts_at, u.ends_at, u.read_at, u.nonbrand, u.brand, u.ambiguous,
           u.total_clicks, u.unclassified_remainder, u.nonbrand_upper_bound
    FROM requested r LEFT JOIN usable u USING (engine)
), totals AS (
    SELECT sum(nonbrand) AS nonbrand_lower_bound,
           CASE WHEN count(nonbrand_upper_bound) = 2 THEN sum(nonbrand_upper_bound) END AS nonbrand_upper_bound,
           jsonb_agg(to_jsonb(e) ORDER BY engine) AS engines
    FROM by_engine e
)
SELECT 'ac03' AS criterion, w.starts_at, w.ends_at, NULL::timestamptz AS accepted_t0,
       w.observed_at, :'evidence_ref'::text AS evidence_ref,
       CASE WHEN t.nonbrand_lower_bound >= 30 THEN 'met'
            WHEN t.nonbrand_upper_bound < 30 THEN 'not_met'
            ELSE 'unknown' END AS result,
       to_jsonb(t) AS metrics
FROM report_window w CROSS JOIN totals t;
