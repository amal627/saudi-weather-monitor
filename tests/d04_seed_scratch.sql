-- D04 synthetic data for a DISPOSABLE database only (never swm).
-- Declared test data: not an upstream observation.
-- Creates a bootstrap run (run_id 1) and one complete NON-test forecast
-- run (run_id 2), because B06 views read only is_test = FALSE runs; that
-- is why it must never run on swm or swm_test.
-- Temperature (and apparent temperature) in the next-24-hour window:
--   Riyadh +1..+12 = 35, +13..+24 = 41 -> 12 hours, first = +13h (13:00Z)
--   Makkah +1..+3 = 41, rest 35        ->  3 hours, first = +1h  (01:00Z)
--   Jeddah, Dammam 35                  ->  0 hours
-- Hours +25..+47 (outside the heat window) differ per city so the hourly
-- rank is visible: Riyadh 37, Makkah 36, Jeddah 34, Dammam 34 (tie).
-- Humidity: Jeddah 60, Dammam 55, Makkah 40, Riyadh 15 (ranks 1..4).
-- Scenarios on top of this: d04_scenario_incomplete.sql, d04_scenario_t06_humidity.sql

DO $$
BEGIN
    IF current_database() IN ('swm', 'swm_test') THEN
        RAISE EXCEPTION 'D04 scratch seed refuses to run on %', current_database();
    END IF;
END $$;

INSERT INTO public.ingestion_runs (kind, is_test, status, reference_hour, started_at)
VALUES ('bootstrap', FALSE, 'published', '2026-01-01T00:00Z', '2026-01-01T00:00Z');

INSERT INTO public.cities (city_id, name, latitude, longitude, timezone, country_code,
                           feature_code, admin_region, source_record)
VALUES
    (104515, 'Makkah', 21.42664, 39.82563, 'Asia/Riyadh', 'SA', 'PPLA', 'Mecca Region', '{}'),
    (105343, 'Jeddah', 21.49012, 39.18624, 'Asia/Riyadh', 'SA', 'PPL',  'Mecca Region', '{}'),
    (108410, 'Riyadh', 24.68773, 46.72185, 'Asia/Riyadh', 'SA', 'PPLC', 'Riyadh Region', '{}'),
    (110336, 'Dammam', 26.43442, 50.10326, 'Asia/Riyadh', 'SA', 'PPLA', 'Eastern Province', '{}');

CREATE TEMP TABLE d04_runs (seq int, run_id bigint);

WITH ins AS (
    INSERT INTO public.ingestion_runs (kind, is_test, status, reference_hour, started_at,
                                       finished_at, published_at, config_snapshot,
                                       expected_cells, accepted_cells, rejected_cells,
                                       inserted_cells, changed_cells, unchanged_cells)
    VALUES ('forecast', FALSE, 'published', '2026-01-01T00:00Z', '2026-01-01T00:00Z',
            '2026-01-01T00:02Z', '2026-01-01T00:02Z',
            '{"alert_threshold_c": 40.0, "alert_variable_id": 1, "fixture": "d04-heat"}',
            576, 576, 0, 576, 0, 0)
    RETURNING run_id
)
INSERT INTO d04_runs SELECT 1, run_id FROM ins;

INSERT INTO public.weather_values (
    city_id, variable_id, valid_at, value, unit, retrieved_at, raw_path, raw_sha256,
    json_pointer, first_seen_run_id, last_seen_run_id, last_changed_run_id,
    first_seen_at, last_seen_at, last_changed_at)
SELECT c.city_id, v.variable_id,
       '2026-01-01T00:00Z'::timestamptz + make_interval(hours => h),
       CASE
           WHEN v.variable_id = 2 THEN
               CASE c.city_id WHEN 105343 THEN 60 WHEN 110336 THEN 55
                              WHEN 104515 THEN 40 ELSE 15 END
           WHEN c.city_id = 108410 AND h BETWEEN 13 AND 24 THEN 41
           WHEN c.city_id = 104515 AND h BETWEEN 1 AND 3 THEN 41
           WHEN h >= 25 THEN
               CASE c.city_id WHEN 108410 THEN 37 WHEN 104515 THEN 36 ELSE 34 END
           ELSE 35
       END,
       CASE WHEN v.variable_id = 2 THEN '%' ELSE '°C' END,
       '2026-01-01T00:01Z', 'test/raw/d04.json', repeat('0', 64),
       '/hourly/x/' || h, r.run_id, r.run_id, r.run_id,
       '2026-01-01T00:01Z', '2026-01-01T00:01Z', '2026-01-01T00:01Z'
FROM d04_runs r
CROSS JOIN (VALUES (104515), (105343), (108410), (110336)) AS c(city_id)
CROSS JOIN (VALUES (1), (2), (3)) AS v(variable_id)
CROSS JOIN generate_series(0, 47) AS h
WHERE r.seq = 1;
