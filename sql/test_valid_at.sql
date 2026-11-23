
BEGIN;

INSERT INTO cities
(city_id, name, latitude, longitude, timezone, country_code, feature_code, source_record)
VALUES
(999999, 'Test City', 21.4, 39.8, 'Asia/Riyadh', 'SA', 'PPL', '{}'::jsonb);

INSERT INTO weather_variables
(variable_id, source_key, unit)
VALUES
(999999, 'test_temperature', 'C');

INSERT INTO ingestion_runs
(kind, is_test, status, reference_hour, started_at)
VALUES
('test', TRUE, 'running', '2026-11-23 14:00:00+00', NOW());

INSERT INTO weather_values
(city_id, variable_id, valid_at, value, unit,
 retrieved_at, raw_path, raw_sha256, json_pointer,
 first_seen_run_id, last_seen_run_id, last_changed_run_id,
 first_seen_at, last_seen_at, last_changed_at)
VALUES
(999999, 999999, '2026-11-23 14:30:00+00', 20, 'C',
 NOW(), 'artifacts/test/sample.json', repeat('a',64), '$.test',
 currval(pg_get_serial_sequence('ingestion_runs','run_id')::regclass),
 currval(pg_get_serial_sequence('ingestion_runs','run_id')::regclass),
 currval(pg_get_serial_sequence('ingestion_runs','run_id')::regclass),
 NOW(), NOW(), NOW());

ROLLBACK;
