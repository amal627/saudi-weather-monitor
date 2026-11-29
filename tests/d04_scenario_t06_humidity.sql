-- D04 dashboard view of the shared T06 case: RH = 150% quarantined.
-- Run AFTER tests/d04_seed_scratch.sql, on a DISPOSABLE database only.
-- Declared synthetic reproduction of the C01/C05 "humidity-150" fixture
-- (same city, hour and JSON pointer as E-B05-publication.txt). The real
-- C05 run is is_test = true, and B06 views never show test runs, so the
-- dashboard can only display this case from a non-test copy like this one.
--
-- Expected for run_id 3:
--   Run counters: expected 576, accepted 575, rejected 1, status
--                 published_with_quarantine; snapshot cells 575.
--   Coverage: temperature 192/192, humidity 191/192 (Makkah 07:00Z = 10:00 AM
--             Saudi time), apparent temperature 192/192.
--   Heat (temperature) unchanged: every city 24/24, Riyadh 12 h, rank 1/2/3/3.
--   v_hourly_analytics: humidity at 07:00Z has 3 cities, rank hidden.
--   No value 150 anywhere in weather_values.

DO $$
BEGIN
    IF current_database() IN ('swm', 'swm_test') THEN
        RAISE EXCEPTION 'D04 scenario refuses to run on %', current_database();
    END IF;
    IF EXISTS (SELECT 1 FROM public.ingestion_runs WHERE run_id >= 3) THEN
        RAISE EXCEPTION 'Scenario already applied: start from a fresh seeded database';
    END IF;
END $$;

INSERT INTO public.ingestion_runs (
    kind, is_test, status, reference_hour, started_at, finished_at, published_at,
    config_snapshot, manifest,
    expected_cells, accepted_cells, rejected_cells,
    inserted_cells, changed_cells, unchanged_cells)
VALUES ('forecast', FALSE, 'published_with_quarantine', '2026-01-01T00:00Z',
        '2026-01-01T00:10Z', '2026-01-01T00:12Z', '2026-01-01T00:12Z',
        '{"alert_threshold_c": 40.0, "alert_variable_id": 1, "fixture": "d04-t06-humidity-150"}',
        '{"quarantine": [{"error_code": "humidity_out_of_range", "city_id": 104515,
           "variable_id": 2, "valid_at_utc": "2026-01-01T07:00:00Z",
           "json_pointer": "/hourly/relative_humidity_2m/7", "raw_value": 150}]}',
        576, 575, 1, 0, 0, 575);

UPDATE public.weather_values
SET last_seen_run_id = 3,
    last_seen_at = '2026-01-01T00:11Z',
    retrieved_at = '2026-01-01T00:11Z'
WHERE last_seen_run_id = 2
  AND NOT (city_id = 104515 AND variable_id = 2 AND valid_at = '2026-01-01T07:00Z');
