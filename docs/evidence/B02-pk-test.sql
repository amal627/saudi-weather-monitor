\set VERBOSITY verbose
\set ON_ERROR_STOP off
\pset pager off
\echo ===== PK DUPLICATE TEST =====
BEGIN;
SAVEPOINT pk_test;
INSERT INTO public.weather_variables(variable_id,source_key,unit)
VALUES (1,'duplicate_test','C');
ROLLBACK TO SAVEPOINT pk_test;
ROLLBACK;
\echo ===== PK TEST FINISHED =====
