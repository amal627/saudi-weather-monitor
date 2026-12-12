# E-B04 — Upsert and Recollection Evidence

## Execution information

- Owner: Member B (Shaden)
- Execution date: 2026-11-24
- Branch: member-b-storage
- Previous revision: 31bfaae4d20cd5fe87cda92726f2d969a02ea8c8
- Scope: B04 implementation and reviewer-requested corrections.

## Final test results

- PostgreSQL integration: 15 passed in 6.61s.
- Regression: 73 passed, 6 subtests passed in 3.03s.
- Both test exit codes: 0.
- Effective writer role: swm_writer.

## T02 — Same acquisition replay

- Run ID: 65.
- Inserted: 0.
- Changed: 0.
- Unchanged: 0.
- Stored snapshot remained identical.
- Result: PASSED.

## T03 — One changed value

- Baseline run: 68.
- New acquisition run: 69.
- Original temperature: 30.0 C.
- Modified temperature: 32.0 C.
- Temperature increase: exactly 2.0 C.
- Inserted: 0.
- Changed: 1.
- Unchanged: 575.
- Total cells: 576.

SQL verification across all cells:

- last_seen advanced: 576.
- last_changed advanced: 1.
- last_changed preserved: 575.
- first_seen preserved: 576.

Changed cell before:

- Value: 30.0.
- first_seen_run_id: 68.
- last_seen_run_id: 68.
- last_changed_run_id: 68.
- All lineage timestamps: 2026-01-01T00:00:00Z.

Changed cell after:

- Value: 32.0.
- first_seen_run_id: 68.
- last_seen_run_id: 69.
- last_changed_run_id: 69.
- first_seen_at: 2026-01-01T00:00:00Z.
- last_seen_at: 2026-01-01T00:20:00Z.
- last_changed_at: 2026-01-01T00:20:00Z.

Result: PASSED.

## T04 — New acquisition with unchanged values

- Baseline run: 66.
- New acquisition run: 67.
- Inserted: 0.
- Changed: 0.
- Unchanged: 576.
- last_seen advanced: 576.
- last_changed preserved: 576.
- first_seen preserved: 576.

Result: PASSED.

## T05 — Shifted forecast window

- Run ID: 71.
- Inserted: 12.
- Changed: 0.
- Unchanged: 564.
- Historical keys: 588.
- Current window keys: 576.

SQL verification:

    SELECT COUNT(*), MIN(valid_at), MAX(valid_at)
    FROM public.weather_values
    WHERE last_seen_run_id = 71;

Observed UTC boundaries:

- First hour: 2026-01-01T01:00:00Z.
- Last hour: 2026-01-03T00:00:00Z.

Result: PASSED.

## T13 — Production protection

A separate local PostgreSQL cluster was initialized
using a dedicated data directory and loopback port.

- Database: swm.
- Host: 127.0.0.1.
- Port: 55432.
- User: b04_t13_admin.
- Baseline synthetic production run: 3.
- Modified test run: 4.
- Original value: 30.0 C.
- Incoming modified test value: 32.0 C.

The modified test batch was submitted with is_test=True
to the isolated database named swm.

Observed rejection:

    Database does not match run mode

Before rejection:

- Weather rows: 576.
- Selected value: 30.0.
- first_seen_run_id: 3.
- last_seen_run_id: 3.
- last_changed_run_id: 3.

After rejection:

- Weather rows: 576.
- Selected value: 30.0.
- All weather rows unchanged: True.
- All ingestion runs unchanged: True.

The complete synthetic transaction was rolled back.

Independent post-test SQL verification:

- Weather rows: 0.
- Ingestion runs: 0.
- Cities: 0.

The isolated PostgreSQL server was stopped successfully.
The original production database was not used.

Older acquisition rejection also passed (run 73).
Conflicting acquisition rejection passed (run 75).

Result: PASSED.

## Writer role verification

- Effective role: swm_writer.
- Baseline run: 83.
- Changed run: 84.
- Original value: 30.0 C.
- New value: 32.0 C.
- Inserted: 0.
- Changed: 1.
- Unchanged: 575.
- Total keys: 576.

Result: PASSED.

## Implementation and B05 handoff

- PostgreSQL ON CONFLICT prevents duplicate keys.
- IS DISTINCT FROM identifies numeric value changes.
- Batch validation occurs before weather-value writes.
- Replay protection uses a deterministic SHA-256 hash.
- B05 must preserve manifest.b04_batch_sha256.
- B05 must keep upsert and publication within the same
  outer transaction.

## Evidence files

- docs/evidence/E-B04-tests.txt
- docs/evidence/E-B04-regression.txt
- docs/evidence/RV-B04.md

## Limitations

- Database tests use synthetic data.
- Standard integration tests run against swm_test.
- T13 uses an isolated cluster with a database named swm.
- Temporary trust authentication is restricted to the
  isolated loopback server, which was stopped after testing.
- Windows integration and WSL regression run separately
  because some existing modules require Linux fcntl.
- Full atomic publication orchestration remains B05 scope.
- Independent review accepted: Amal Mustafa approved B04 on 24 November 2026. See the B04 decision in `docs/review-log.md`.
