D02 — Consistent dashboard snapshot

Repository layout

- src/weather_project/dashboard_data.py — read-only snapshot provider.
- tests/test_dashboard_snapshot.py — fast unit tests, including injected DB error.
- tests/verify_d02_postgres.py — PostgreSQL 17 checks: T10, T17, and DB error handling.
- docs/evidence/E-D02-snapshot.txt — evidence record.

Project alignment

- Uses B06 tables public.ingestion_runs and public.weather_values.
- Reads v_weather_enriched, v_hourly_analytics, v_city_summary, and v_daily_analytics.
- Uses A05 settings: DB_HOST, DB_PORT, DB_NAME, DB_USER=swm_reader, DB_PASSWORD.
- Does not collect weather, write production weather data, or call the weather API.

Run from the repository root

    PYTHONPATH=src pytest -q tests/test_dashboard_snapshot.py
    python -m py_compile tests/verify_d02_postgres.py src/weather_project/dashboard_data.py
    PYTHONPATH=src python tests/verify_d02_postgres.py

Integration environment

The integration script requires D02_ADMIN_DSN and D02_READER_DSN. Keep their
values private; do not paste them into evidence or chat. It refuses to run its
synthetic fixture unless the admin and reader connections target swm_test.
Use only a disposable PostgreSQL 17 database, never production.

T10 — Consistent snapshot and analytical values

T10 creates synthetic round A data, opens read_dashboard_snapshot through the
reader connection, and pauses after the REPEATABLE READ snapshot is established.
A separate admin connection publishes round B and increments all 576 weather
cells. The first snapshot must retain A; the next snapshot must select B.

The test verifies:
- selected run IDs and per-view run_id consistency;
- all 576 weather keys and exact values in A and B;
- row counts for all four analytical views;
- changes in the non-metadata output fields of hourly, city summary, and daily
  analytical views between A and B.

T17 — Reader permissions

T17 verifies current_database() is swm_test and current_user is swm_reader,
confirms SELECT access, and checks that INSERT is rejected with SQLSTATE 42501.
It rolls back after the expected permission error.

Database error handling

The integration script injects a psycopg QueryCanceled error during the
latest-attempt query, verifies read_dashboard_snapshot wraps it as
DashboardReadError, and checks the connection transaction status returns to
IDLE.

Commit identity

The previously supplied 85ba3eddc6396b2293000d596000edde4a085dcb is the B06
base commit, not a D02 commit. No D02 commit hash is available yet. Record the
actual D02 implementation commit after committing these files; do not invent
or reuse the B06 hash.

Important evidence status

No fresh PostgreSQL integration output is claimed in this package. After
placing these files in the listed repository paths, rerun the commands above
and copy the actual terminal output into docs/evidence/E-D02-snapshot.txt.
