\set ON_ERROR_STOP off
\set VERBOSITY verbose
\pset pager off

\echo ===== B02 T17 CONSTRAINT TESTS =====
BEGIN;

INSERT INTO cities (city_id,name,latitude,longitude,timezone,country_code,feature_code,source_record)
VALUES (987654321,'B02 Test City',21.4,39.8,'Asia/Riyadh','SA','PPL','{}');

INSERT INTO ingestion_runs (kind,is_test,status,reference_hour,started_at)
VALUES ('test',true,'running',date_trunc('hour',now()),now())
RETURNING run_id AS test_run_id \gset

\echo ===== FOREIGN KEY: EXPECT 23503 =====
SAVEPOINT fk_test;
INSERT INTO weather_values
(city_id,variable_id,valid_at,value,unit,retrieved_at,raw_path,raw_sha256,json_pointer,first_seen_run_id,last_seen_run_id,last_changed_run_id,first_seen_at,last_seen_at,last_changed_at)
VALUES
(987654322,1,'2026-11-23 00:00+00',20,'C',now(),'test','abc','/',:test_run_id,:test_run_id,:test_run_id,now(),now(),now());
ROLLBACK TO SAVEPOINT fk_test;

\echo ===== HUMIDITY 150: EXPECT 23514 =====
SAVEPOINT humidity_test;
INSERT INTO weather_values
(city_id,variable_id,valid_at,value,unit,retrieved_at,raw_path,raw_sha256,json_pointer,first_seen_run_id,last_seen_run_id,last_changed_run_id,first_seen_at,last_seen_at,last_changed_at)
VALUES
(987654321,2,'2026-11-23 00:00+00',150,'%',now(),'test','abc','/',:test_run_id,:test_run_id,:test_run_id,now(),now(),now());
ROLLBACK TO SAVEPOINT humidity_test;

\echo ===== NaN: EXPECT 23514 =====
SAVEPOINT nan_test;
INSERT INTO weather_values
(city_id,variable_id,valid_at,value,unit,retrieved_at,raw_path,raw_sha256,json_pointer,first_seen_run_id,last_seen_run_id,last_changed_run_id,first_seen_at,last_seen_at,last_changed_at)
VALUES
(987654321,1,'2026-11-23 00:00+00','NaN','C',now(),'test','abc','/',:test_run_id,:test_run_id,:test_run_id,now(),now(),now());
ROLLBACK TO SAVEPOINT nan_test;

\echo ===== Infinity: EXPECT 23514 =====
SAVEPOINT infinity_test;
INSERT INTO weather_values
(city_id,variable_id,valid_at,value,unit,retrieved_at,raw_path,raw_sha256,json_pointer,first_seen_run_id,last_seen_run_id,last_changed_run_id,first_seen_at,last_seen_at,last_changed_at)
VALUES
(987654321,1,'2026-11-23 00:00+00','Infinity','C',now(),'test','abc','/',:test_run_id,:test_run_id,:test_run_id,now(),now(),now());
ROLLBACK TO SAVEPOINT infinity_test;

\echo ===== NON-HOURLY TIMESTAMP: EXPECT 23514 =====
SAVEPOINT hour_test;
INSERT INTO weather_values
(city_id,variable_id,valid_at,value,unit,retrieved_at,raw_path,raw_sha256,json_pointer,first_seen_run_id,last_seen_run_id,last_changed_run_id,first_seen_at,last_seen_at,last_changed_at)
VALUES
(987654321,1,'2026-11-23 00:30+00',20,'C',now(),'test','abc','/',:test_run_id,:test_run_id,:test_run_id,now(),now(),now());
ROLLBACK TO SAVEPOINT hour_test;

ROLLBACK;
\echo ===== FINAL ROLLBACK COMPLETED =====
