# B07 - T14 Reproduction Instructions

## 1. Requirements

Use the repository root, local Docker, PostgreSQL 17,
and a Python environment with pytest and psycopg.

Use synthetic data only. Never use the real production database.
The container name and port must be available before setup.

## 2. Create isolated PostgreSQL

    export SWM_B07_TEST_PASSWORD="$(python -c 'import secrets; print(secrets.token_hex(24))')"

    docker run -d \
      --name swm-b07-snapshot-test \
      --label swm.purpose=b07-synthetic-test \
      -e POSTGRES_USER=b07_admin \
      -e POSTGRES_DB=swm \
      -e POSTGRES_PASSWORD="$SWM_B07_TEST_PASSWORD" \
      -p 127.0.0.1:55436:5432 \
      postgres:17

Wait until PostgreSQL is ready:

    docker exec swm-b07-snapshot-test pg_isready -h 127.0.0.1 -U b07_admin -d swm

Repeat until the server accepts connections.

## 3. Initialize schema and views

    docker exec swm-b07-snapshot-test psql -v ON_ERROR_STOP=1 -U b07_admin -d swm -c "CREATE ROLE swm_reader NOLOGIN;"

    docker exec -i swm-b07-snapshot-test psql -v ON_ERROR_STOP=1 -U b07_admin -d swm < sql/001_schema.sql

    docker exec -i swm-b07-snapshot-test psql -v ON_ERROR_STOP=1 -U b07_admin -d swm < sql/migrations/002_city_provenance.sql

    docker exec -i swm-b07-snapshot-test psql -v ON_ERROR_STOP=1 -U b07_admin -d swm < sql/003_views.sql

    docker exec swm-b07-snapshot-test psql -v ON_ERROR_STOP=1 -U b07_admin -d swm -c "INSERT INTO public.weather_variables (variable_id, source_key, unit) VALUES (1, 'temperature_2m', '°C'), (2, 'relative_humidity_2m', '%'), (3, 'apparent_temperature', '°C');"

## 4. Verify isolation

    docker inspect --format '{{index .Config.Labels "swm.purpose"}}' swm-b07-snapshot-test

    docker port swm-b07-snapshot-test

    docker exec swm-b07-snapshot-test psql -U b07_admin -d swm -c "SELECT current_database(), current_user, version();"

    docker exec swm-b07-snapshot-test psql -U b07_admin -d swm -c "SELECT (SELECT COUNT(*) FROM cities) AS cities, (SELECT COUNT(*) FROM ingestion_runs) AS runs, (SELECT COUNT(*) FROM weather_values) AS cells, (SELECT COUNT(*) FROM weather_variables) AS variables;"

Required label: b07-synthetic-test.
Required host binding: 127.0.0.1:55436.
Required database: swm.
Required user: b07_admin.
Expected counts: 0 cities, 0 runs, 0 cells, 3 variables.

Stop if any requirement does not match.

## 5. Run T14

Use a clean checkout of tested commit:

    179896da90627a598744c6d75d38bbc8e24cc2cf

The actual retest results are recorded in E-B07-tests.txt.

    git rev-parse HEAD
    git diff --quiet
    git diff --cached --quiet

Stop if either Git diff command returns a nonzero status.

    export SWM_B07_INTEGRATION=1

    export SWM_B07_TEST_PASSWORD="$(docker exec swm-b07-snapshot-test sh -c 'printf "%s" "$POSTGRES_PASSWORD"')"

    PYTHONPATH=src python -m pytest tests/test_lineage.py -k test_t14_capture_snapshot -v -s

## 6. Expected results

- Snapshot capture: PASS
- Snapshot cells: 576/576
- Geographic references: 4/4
- All four views share run ID: PASS
- SQL-to-manifest-to-raw run ID: PASS
- Independent geographic run ID: PASS
- SHA-256 and JSON pointer: PASS
- Captured aggregate lineage: PASS
- Snapshot transaction closed: PASS
- B07 end-to-end snapshot: PASS
- Isolated synthetic data cleaned up
- 1 passed, 61 deselected

These are expected results, not actual reviewer evidence.

## 7. Verify cleanup

    docker exec swm-b07-snapshot-test psql -U b07_admin -d swm -c "SELECT (SELECT COUNT(*) FROM cities) AS cities, (SELECT COUNT(*) FROM ingestion_runs) AS runs, (SELECT COUNT(*) FROM weather_values) AS cells;"

Expected counts: 0, 0, 0.

The dedicated container may be removed after testing
only after verifying its ownership and isolation label.

No real production database is required.
