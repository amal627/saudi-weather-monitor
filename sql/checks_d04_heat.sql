-- D04 independent check (reviewer: B), written against sql/001_schema.sql.
-- It reads weather_values and ingestion_runs directly and does NOT use
-- v_city_summary or v_weather_enriched, so it is a second computation,
-- not the view compared with itself.
--
-- Usage (reader account), with the run_id shown on the dashboard:
--   psql -U swm_reader -d swm -v run_id=<run_id> -f sql/checks_d04_heat.sql
--
-- Sections: (1) heat summary per city, (2) run header, (3) hourly city rank
-- per hour and variable, (4) rank comparison with v_hourly_analytics,
-- (5) publication coverage per variable.
--
-- Rules: window = (reference_hour, reference_hour + 24h];
-- exceedance = value > alert_threshold_c from the run's own config_snapshot;
-- hot_hours / first_exceedance are NULL unless all 24 readings exist.

SET TIME ZONE 'UTC';

-- (1) Heat summary per city.
WITH r AS (
    SELECT
        run_id,
        reference_hour,
        CASE WHEN jsonb_typeof(config_snapshot -> 'alert_threshold_c') = 'number'
             THEN (config_snapshot ->> 'alert_threshold_c')::double precision
        END AS threshold_c,
        COALESCE((config_snapshot ->> 'alert_variable_id')::integer, 1) AS variable_id
    FROM public.ingestion_runs
    WHERE run_id = :run_id
),
cells AS (
    SELECT c.city_id, c.name AS city_name, r.threshold_c, w.valid_at, w.value, w.retrieved_at
    FROM r
    CROSS JOIN public.cities AS c
    LEFT JOIN public.weather_values AS w
           ON w.city_id = c.city_id
          AND w.variable_id = r.variable_id
          AND w.last_seen_run_id = r.run_id
          AND w.valid_at >  r.reference_hour
          AND w.valid_at <= r.reference_hour + INTERVAL '24 hours'
    WHERE c.city_id IN (104515, 105343, 108410, 110336)
)
SELECT
    city_id,
    city_name,
    threshold_c,
    count(value)                                                  AS available_hours,
    CASE WHEN count(value) = 24 AND threshold_c IS NOT NULL
         THEN count(*) FILTER (WHERE value > threshold_c) END     AS hot_hours,
    CASE WHEN count(value) = 24 AND threshold_c IS NOT NULL
         THEN min(valid_at) FILTER (WHERE value > threshold_c) END AS first_exceedance,
    max(value)                                                    AS max_temperature,
    max(retrieved_at)                                             AS last_retrieved_at
FROM cells
GROUP BY city_id, city_name, threshold_c
ORDER BY city_id;

-- (2) Run header for the evidence file.
SELECT run_id, kind, is_test, status, reference_hour,
       reference_hour AT TIME ZONE 'Asia/Riyadh' AS reference_hour_riyadh,
       published_at
FROM public.ingestion_runs
WHERE run_id = :run_id;

-- (3) Hourly city rank, from weather_values (not from the views).
-- Rank = DENSE_RANK by value DESC within one hour and one variable,
-- shown only when all 4 cities have a reading; '-' means hidden.
WITH r AS (
    SELECT run_id, reference_hour FROM public.ingestion_runs WHERE run_id = :run_id
),
cells AS (
    SELECT w.variable_id, w.valid_at, c.name AS city_name, w.value,
           count(*) OVER (PARTITION BY w.variable_id, w.valid_at) AS cities_present,
           dense_rank() OVER (PARTITION BY w.variable_id, w.valid_at
                              ORDER BY w.value DESC) AS rnk
    FROM r
    JOIN public.weather_values AS w ON w.last_seen_run_id = r.run_id
    JOIN public.cities AS c ON c.city_id = w.city_id
    WHERE w.valid_at >= r.reference_hour
      AND w.valid_at <  r.reference_hour + INTERVAL '48 hours'
)
SELECT variable_id,
       valid_at,
       valid_at AT TIME ZONE 'Asia/Riyadh' AS valid_at_riyadh,
       cities_present,
       string_agg(city_name || '=' || CASE WHEN cities_present = 4 THEN rnk::text ELSE '-' END
                  || ' (' || value || ')', ', ' ORDER BY city_name) AS ranks
FROM cells
GROUP BY variable_id, valid_at, cities_present
ORDER BY variable_id, valid_at;

-- (4) Comparison with B06 v_hourly_analytics for the same run.
-- Expected: rank_mismatches = 0 and hidden_hours as listed in the scenario.
WITH r AS (
    SELECT run_id, reference_hour FROM public.ingestion_runs WHERE run_id = :run_id
),
cells AS (
    SELECT w.city_id, w.variable_id, w.valid_at,
           count(*) OVER (PARTITION BY w.variable_id, w.valid_at) AS cities_present,
           dense_rank() OVER (PARTITION BY w.variable_id, w.valid_at
                              ORDER BY w.value DESC) AS rnk
    FROM r
    JOIN public.weather_values AS w ON w.last_seen_run_id = r.run_id
    WHERE w.valid_at >= r.reference_hour
      AND w.valid_at <  r.reference_hour + INTERVAL '48 hours'
),
independent AS (
    SELECT city_id, variable_id, valid_at,
           CASE WHEN cities_present = 4 THEN rnk END AS city_rank
    FROM cells
)
SELECT
    (SELECT count(*) FROM independent)                                 AS independent_rows,
    (SELECT count(*) FROM public.v_hourly_analytics WHERE run_id = :run_id) AS view_rows,
    count(*) FILTER (WHERE i.city_id IS NULL OR h.city_id IS NULL
                     OR i.city_rank IS DISTINCT FROM h.city_rank)      AS rank_mismatches,
    count(DISTINCT (i.variable_id, i.valid_at)) FILTER (WHERE i.city_rank IS NULL) AS hidden_hours
FROM independent AS i
FULL JOIN (SELECT * FROM public.v_hourly_analytics WHERE run_id = :run_id) AS h
       ON h.city_id = i.city_id AND h.variable_id = i.variable_id AND h.valid_at = i.valid_at;

-- (5) Publication coverage: run counters vs cells actually published.
SELECT r.status, r.expected_cells, r.accepted_cells, r.rejected_cells,
       (SELECT count(*) FROM public.weather_values w WHERE w.last_seen_run_id = r.run_id)
           AS published_cells,
       (SELECT count(*) FROM public.weather_values w
         WHERE w.last_seen_run_id = r.run_id AND w.variable_id = 1) AS temperature_cells,
       (SELECT count(*) FROM public.weather_values w
         WHERE w.last_seen_run_id = r.run_id AND w.variable_id = 2) AS humidity_cells,
       (SELECT count(*) FROM public.weather_values w
         WHERE w.last_seen_run_id = r.run_id AND w.variable_id = 3) AS apparent_cells,
       (SELECT count(*) FROM public.weather_values w
         WHERE w.variable_id = 2 AND w.value > 100) AS humidity_values_over_100
FROM public.ingestion_runs AS r
WHERE r.run_id = :run_id;
