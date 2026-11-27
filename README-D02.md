# D02 — Consistent dashboard snapshot

## Files

| Path | Purpose |
|---|---|
| `src/weather_project/dashboard_data.py` | Read-only snapshot provider |
| `tests/test_dashboard_snapshot.py` | Unit tests (fake connection, no database) |
| `tests/verify_d02_postgres.py` | PostgreSQL 17 checks: T10, DB error, T17 |
| `scripts/record_d02_evidence.py` | Runs both on a committed version and writes the evidence |
| `docs/evidence/E-D02-snapshot.txt` | Generated evidence: tested commit and raw output |

## Project alignment

- Uses the B06 tables `public.cities`, `public.ingestion_runs` and `public.weather_values`.
- Reads the B06 views `v_weather_enriched`, `v_hourly_analytics`, `v_city_summary` and `v_daily_analytics`.
- Uses the A05 settings `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER=swm_reader`, `DB_PASSWORD`.
- Does not collect data or call the weather API.

## What is checked

**Unit tests**

- The snapshot uses one `REPEATABLE READ READ ONLY` transaction.
- No published run gives empty datasets; a failed attempt does not replace the last publication.
- Rows from another run are rejected.
- A simulated PostgreSQL error (published-run, latest-attempt and view query) becomes
  `DashboardReadError`, and the transaction is rolled back and closed.
- T17 stops before `INSERT` when the reader is not on `swm_test` or has the
  `INSERT` privilege.

**T10 — consistent snapshot**

Both fixture runs are `is_test = TRUE` and exist only in `swm_test`.

The dashboard path and the B06 views select real runs only (`is_test = FALSE`), and
this stays unchanged. For the test, the script builds temporary copies of the views in
schema `d02_test_views` from `sql/003_views.sql`, changing only the schema and the
`is_test` filter, and points the provider's queries at them. The schema is dropped
afterwards. The check also asserts that the unmodified dashboard path returns neither
test run. So T10 exercises the provider and the view logic from the committed SQL
file, not the deployed `public` views.

Round A is created, the reader pauses after selecting the published run, and a
second connection publishes round B (all 576 values + 1).

- Snapshot A (read across the publication) holds only A values; the next snapshot
  holds only B values.
- Every row of the four views is checked against values computed in Python from the
  fixture: readings, 3-hour average, hourly change, ranks, coverage, `hot_hours`,
  `first_exceedance`, maximum temperature and daily results.
- With threshold 35, the fixture gives `hot_hours` 4 in A and 14 in B.
- Run IDs, latest attempt, counters, row counts and closed transactions are asserted.

**DB error (real PostgreSQL)**

One view query is replaced with `SELECT 1 / 0` (SQLSTATE `22012`). The check
asserts `DashboardReadError`, an idle connection, and a successful read afterwards.

**T17 — reader permissions**

Asserts, in order: `current_user = swm_reader`, `current_database() = swm_test`,
`has_table_privilege(current_user, 'public.ingestion_runs', 'INSERT') = false`, and a
successful read. Then it attempts the `INSERT` and expects SQLSTATE `42501` and no
open transaction.

## Review the tested version

With the Git bundle sent alongside this folder:

```bash
git clone D02-member-b-storage.bundle -b member-b-storage d02-review
cd d02-review
git checkout <Tested D02 commit from docs/evidence/E-D02-snapshot.txt>
```

## Run and record the evidence

Needs PostgreSQL 17 with the B06 schema, views and roles loaded in a disposable
database named `swm_test`, plus `pytest` and `psycopg`. The cities and weather
tables must not already contain the four fixture cities. Never use production.

Run from the repository root.

1. Commit the code:

   ```
   git add src/weather_project/dashboard_data.py tests/test_dashboard_snapshot.py tests/verify_d02_postgres.py scripts/record_d02_evidence.py README-D02.md
   git commit -m "D02: consistent snapshot with T10 value checks, DB error test and T17 database guard"
   ```

2. Set the connection strings locally (never commit them).

   Bash:

   ```bash
   export D02_ADMIN_DSN='host=127.0.0.1 port=55432 dbname=swm_test user=<admin> password=<password>'
   export D02_READER_DSN='host=127.0.0.1 port=55432 dbname=swm_test user=swm_reader password=<password>'
   ```

   PowerShell:

   ```powershell
   $env:D02_ADMIN_DSN  = 'host=127.0.0.1 port=55432 dbname=swm_test user=<admin> password=<password>'
   $env:D02_READER_DSN = 'host=127.0.0.1 port=55432 dbname=swm_test user=swm_reader password=<password>'
   ```

3. Run the tests and write the evidence:

   ```
   python scripts/record_d02_evidence.py
   ```

4. If it ends with `Overall result: PASS`, commit the evidence:

   ```
   git add docs/evidence/E-D02-snapshot.txt
   git commit -m "D02: record test evidence"
   ```

The evidence records the commit from step 1 (the tested code), not the commit
from step 4. Run IDs differ between runs, so they are recorded only in the
evidence file.

To run the commands separately:

```bash
PYTHONPATH=src pytest -q tests/test_dashboard_snapshot.py
PYTHONPATH=src python tests/verify_d02_postgres.py
```
