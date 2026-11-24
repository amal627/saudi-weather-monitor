# RV-B04 — Upsert and Recollection Review

## Task information

- Task: B04 — Upsert and recollection
- Owner: Member B (Shaden)
- Reviewer: Member A
- Dependency: B03
- Next task: B05
- Implementation status: Completed and tested
- Review status: Pending independent review

## Implementation files

- sql/007_upsert.sql
- src/weather_project/db.py
- tests/test_database.py

## Evidence

- docs/evidence/E-B04-upsert.md
- docs/evidence/E-B04-tests.txt
- docs/evidence/E-B04-regression.txt

## Verified execution results

- B04 PostgreSQL integration: 15 passed in 6.61s
- Standard integration tests: 14 passed on swm_test
- T13 production protection: 1 passed on isolated swm (port 55432)
- Existing regression suite: 73 passed in 3.03s
- Additional subtests: 6 passed
- Successful test exit codes: 0
- Effective database role: swm_writer
- Initial insertion: 576 cells
- Same acquisition replay: no changes
- New acquisition: 576 unchanged cells
- Single value change: +2.0 C, 1 changed, 575 unchanged
- Shifted window: 12 inserted, 564 unchanged
- Historical keys after shift: 588
- Current window keys: 576
- Older and conflicting acquisitions: rejected
- Rejected batches preserve existing weather values

## Implementation decisions

- Uses PostgreSQL ON CONFLICT upsert.
- Uses IS DISTINCT FROM for numeric value changes.
- Preserves first_seen lineage.
- Advances last_seen for newer acquisitions.
- Advances last_changed only when the value changes.
- Validates the entire accepted batch before writing.
- Uses a transaction and advisory transaction lock.
- Uses deterministic SHA-256 replay protection.
- Integrates B03 string run IDs with database BIGINT IDs.
- Rejects mismatched database modes.

## Reviewer checklist

- [ ] Verify unique weather cell keys.
- [ ] Verify same-acquisition replay.
- [ ] Verify last_seen and last_changed separation.
- [ ] Verify inserted, changed and unchanged counts.
- [ ] Verify shifted-window behavior.
- [ ] Verify rejection of older acquisitions.
- [ ] Verify rejection of conflicting acquisitions.
- [ ] Verify batch rollback and unchanged snapshots.
- [ ] Verify writer permissions.
- [ ] Verify test and production isolation.
- [ ] Review acceptance tests T02-T05 and T13.
- [ ] Verify B05 handoff requirements.

## B05 handoff

B05 must:

- Pass the database BIGINT run ID and B03 accepted cells
  to upsert_batch.
- Preserve manifest.b04_batch_sha256 when finalizing
  the run manifest.
- Keep the upsert, final manifest and publication status
  within the same outer database transaction.
- Enforce complete batch accounting and publication rules.
- Maintain the collector-level locking contract.
- Publish only after all required checks succeed.

## Limitations

- All database tests used synthetic data.
- 14 integration tests used swm_test.
- T13 used a separate isolated database named swm
  on loopback port 55432.
- The original production database was not used.
- Test transactions were rolled back.
- Writer permissions were tested using SET LOCAL ROLE.
- Windows integration and WSL regression tests were
  executed separately because of platform limitations.
- Full atomic publication orchestration remains B05 scope.
- Independent reviewer approval has not yet been recorded.

## Reviewer findings

Findings 1, 3 and 4 received; see corrections below.

## Owner corrections

Completed; pending independent re-review.

## Final review decision

Pending.

---

## Reviewer-requested corrections — 2026-11-24

### Finding 1 — T13 production protection

Owner correction: COMPLETED.

Added an integration test that submits a modified test
batch to an isolated PostgreSQL database named swm.

- Dedicated loopback port: 55432.
- Synthetic production baseline: 576 cells.
- Baseline run: 3.
- Modified test run: 4.
- Original temperature: 30.0 C.
- Incoming test temperature: 32.0 C.
- Rejection: Database does not match run mode.
- Weather rows before and after: 576.
- All weather rows remained identical.
- All ingestion runs remained identical.
- Older acquisition rejection also passed.

After rollback, independent SQL queries confirmed zero
weather rows, ingestion runs and cities.

The isolated server was stopped successfully.
The original production database was not used.

### Finding 3 — T03, T04 and T05 verification

Owner correction: COMPLETED.

T03:
- Temperature increased by exactly 2.0 C.
- last_seen advanced for all 576 cells.
- last_changed advanced for exactly one cell.
- last_changed remained unchanged for 575 cells.
- first_seen remained unchanged for all 576 cells.

T04:
- last_seen advanced for all 576 cells.
- last_changed remained unchanged for all 576 cells.
- first_seen remained unchanged for all 576 cells.

T05:
- New keys: 12.
- Historical keys: 588.
- Current window keys: 576.
- First UTC hour: 2026-01-01T01:00:00Z.
- Last UTC hour: 2026-01-03T00:00:00Z.

All three tests passed.

### Finding 4 — Reproduction instructions

Owner correction: COMPLETED.

#### A. Standard integration database

Use an authorized local development PostgreSQL server.
Do not execute initialization against a production server.

1. Open Windows PowerShell in the repository root.
2. Configure the local .env.db file with valid development
   database settings. Never commit credentials.
3. Ensure PostgreSQL command-line tools are on PATH.
4. Initialize the test database using:

       .\init-db.ps1 -Database swm_test

   The initialization script also ensures both database
   names exist and configures shared PostgreSQL roles.
   Therefore, use it only on an authorized development
   instance.

5. Verify that swm_test contains the required schema,
   three weather variables and no existing weather rows.
   Do not delete existing data to satisfy this prerequisite.

6. Use a Python environment containing the project
   dependencies, pytest and psycopg.

7. Enable and execute the standard integration tests:

       $python = Join-Path $env:USERPROFILE ".venvs\swm-b04\Scripts\python.exe"
       $env:PYTHONPATH = Join-Path (Get-Location).Path "src"
       $env:SWM_B04_INTEGRATION = "1"
       Remove-Item Env:SWM_B04_T13_ISOLATED -ErrorAction SilentlyContinue
       & $python -m pytest tests/test_database.py -v -s --tb=short

Without SWM_B04_INTEGRATION=1, database integration
tests are skipped.

The isolated T13 test additionally requires
SWM_B04_T13_ISOLATED=1.

#### B. Isolated T13 database setup

Use native Windows PowerShell and a separate PostgreSQL
cluster. Never reuse the original production data directory.

The following initialization is for a fresh isolated
directory only. For an existing isolated cluster, verify
its identity and reuse it without running initdb again.

       $pg = "C:\Program Files\PostgreSQL\18\bin"
       $root = Join-Path $env:LOCALAPPDATA "SWM-B04-T13-isolated"
       $data = Join-Path $root "data"
       $log = Join-Path $root "postgresql.log"

Verify port 55432 is unused before starting the cluster.

For a fresh cluster:

       New-Item -ItemType Directory -Force -Path $root
       & "$pg\initdb.exe" -D $data -U b04_t13_admin -A trust -E UTF8 --no-locale

Configure postgresql.conf:

       listen_addresses = '127.0.0.1'
       port = 55432
       timezone = 'UTC'

Start and verify the isolated server:

       & "$pg\pg_ctl.exe" -D $data -l $log -w start
       & "$pg\pg_ctl.exe" -D $data status
       & "$pg\pg_isready.exe" -h 127.0.0.1 -p 55432 -U b04_t13_admin -d postgres -t 5

For a fresh isolated database, execute from the repository
root:

       & "$pg\createdb.exe" -h 127.0.0.1 -p 55432 -U b04_t13_admin swm
       & "$pg\psql.exe" -h 127.0.0.1 -p 55432 -U b04_t13_admin -d swm -v ON_ERROR_STOP=1 -f sql/001_schema.sql
       & "$pg\psql.exe" -h 127.0.0.1 -p 55432 -U b04_t13_admin -d swm -v ON_ERROR_STOP=1 -f sql/002_seed_variables.sql

Verify the target database identity and port:

       & "$pg\psql.exe" -h 127.0.0.1 -p 55432 -U b04_t13_admin -d swm -c "SELECT current_database(), current_user, inet_server_port();"

Expected identity: swm, b04_t13_admin, 55432.

Confirm that weather_values, ingestion_runs and cities
are empty and weather_variables contains three rows.

Stop immediately if initialization or verification fails.

#### C. Full integration execution

With both local test environments available:

       $env:SWM_B04_INTEGRATION = "1"
       $env:SWM_B04_T13_ISOLATED = "1"
       $env:PYTHONIOENCODING = "utf-8"
       & $python -m pytest tests/test_database.py -v -s --tb=short

Observed result on 2026-11-24:

- 15 passed in 6.61s.
- Exit code: 0.

After execution, verify that the isolated database has
zero weather rows, ingestion runs and cities.

Stop the isolated server:

       & "$pg\pg_ctl.exe" -D $data -m fast -w stop

Remove temporary integration flags:

       Remove-Item Env:SWM_B04_INTEGRATION -ErrorAction SilentlyContinue
       Remove-Item Env:SWM_B04_T13_ISOLATED -ErrorAction SilentlyContinue

Temporary trust authentication is used only for the
isolated loopback cluster. Do not leave it running.

#### D. Regression execution

In WSL, activate the project Python environment and run:

       PYTHONPATH=src python -m pytest tests --ignore=tests/test_database.py -v --tb=short

Observed result:

- 73 passed, 6 subtests passed in 3.03s.
- Exit code: 0.

Windows integration and WSL regression are executed
separately because existing modules depend on Linux fcntl.

## Final owner verification

- All supplied reviewer findings (1, 3 and 4) addressed.
- Integration tests: 15 passed.
- Regression tests: 73 passed.
- Subtests: 6 passed.
- Failed tests: 0.
- Production implementation unchanged during corrections.
- Evidence files updated.

Evidence:

- docs/evidence/E-B04-upsert.md
- docs/evidence/E-B04-tests.txt
- docs/evidence/E-B04-regression.txt
- tests/test_database.py

Owner status: Corrections completed; ready for re-review.

Independent reviewer decision: PENDING.

B05 atomic publication remains outside B04 scope.
