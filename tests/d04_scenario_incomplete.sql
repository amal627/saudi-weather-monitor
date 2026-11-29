-- D04 scenario "incomplete": Makkah 23/24 temperature readings.
-- Run AFTER tests/d04_seed_scratch.sql, on a DISPOSABLE database only.
-- Declared synthetic test data, not an upstream observation.
--
-- A new acquisition (run_id 3, published_with_quarantine) re-sees every
-- cell of run 2 except Makkah temperature at 2026-01-01T05:00Z, which is
-- treated as a rejected scalar (null value). As in B05's T06 behaviour,
-- the old value keeps last_seen_run_id = 2 and is excluded from run 3.
--
-- Expected for run_id 3:
--   v_city_summary: Makkah available_hours 23, hot_hours NULL,
--                   first_exceedance NULL, city_rank NULL for all cities;
--                   Riyadh 24 / 12 h / 13:00Z; Jeddah, Dammam 24 / 0 h.
--   v_hourly_analytics: temperature at 05:00Z has 3 cities, rank hidden.
--   Run counters: expected 576, accepted 575, rejected 1;
--                 snapshot cells 575 (temperature 191/192).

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
        '{"alert_threshold_c": 40.0, "alert_variable_id": 1, "fixture": "d04-incomplete"}',
        '{"quarantine": [{"error_code": "invalid_numeric_type", "city_id": 104515,
           "variable_id": 1, "valid_at_utc": "2026-01-01T05:00:00Z",
           "json_pointer": "/hourly/temperature_2m/5", "raw_value": null}]}',
        576, 575, 1, 0, 0, 575);

UPDATE public.weather_values
SET last_seen_run_id = 3,
    last_seen_at = '2026-01-01T00:11Z',
    retrieved_at = '2026-01-01T00:11Z'
WHERE last_seen_run_id = 2
  AND NOT (city_id = 104515 AND variable_id = 1 AND valid_at = '2026-01-01T05:00Z');
