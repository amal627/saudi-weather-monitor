-- D04 independent check (reviewer: B), written against sql/001_schema.sql.
-- It reads weather_values and ingestion_runs directly and does NOT use
-- v_city_summary or v_weather_enriched, so it is a second computation,
-- not the view compared with itself.
--
-- Usage (reader account), with the run_id shown on the dashboard:
--   psql -U swm_reader -d swm -v run_id=<run_id> -f sql/checks_d04_heat.sql
--
-- Rules: window = (reference_hour, reference_hour + 24h];
-- exceedance = value > alert_threshold_c from the run's own config_snapshot;
-- hot_hours / first_exceedance are NULL unless all 24 readings exist.

SET TIME ZONE 'UTC';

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

-- Run header for the evidence file.
SELECT run_id, kind, is_test, status, reference_hour,
       reference_hour AT TIME ZONE 'Asia/Riyadh' AS reference_hour_riyadh,
       published_at
FROM public.ingestion_runs
WHERE run_id = :run_id;
