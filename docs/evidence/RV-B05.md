# RV-B05 — Atomic Publication and Run Audit

## Task Information

- Project: Saudi Weather Monitor
- Task: B05
- Owner: Member B
- Reviewer: Member A
- Dependencies: B04, C03, A02
- Implementation status: Completed
- Review status: Corrections implemented; pending re-review

## Implementation Outputs

- `src/weather_project/db.py`
- `src/weather_project/transforms.py`
- `src/weather_project/manifest.py`
- `tests/test_publication.py`
- `docs/evidence/E-B05-publication.txt`

## Implementation Summary

- Artifact settings validated before collection and audit creation.
- Session-level advisory lock for forecast collection.
- Committed running audit record before collection.
- Atomic publication of accepted cells and publication marker.
- Separate failure audit after transaction rollback.
- Structural failure audit includes error code, field path,
  city ID, raw response path, SHA-256 and metadata path.
- Scalar rejection with published_with_quarantine status.
- Balanced publication and change counters.
- Preservation of the B04 batch fingerprint.
- Manifest serialization and atomic artifact export.
- Post-commit export warning and independent export retry.
- Separation of production and test database operations.

## Acceptance Test Results

| Test | Scenario | Result |
|---|---|---|
| Baseline | Complete 576-cell publication | PASS |
| T06 | Humidity value of 150 | PASS |
| T06 | Null scalar value | PASS |
| T07 | Missing hourly array | PASS |
| T07 | Incorrect temperature unit | PASS |
| T07 | Timestamp gap | PASS |
| T07 | Simulated city timeout | PASS |
| T09 | Database failure after prior writes | PASS |
| T09 | Post-commit export failure | PASS |
| T09 | Independent export retry | PASS |
| Review | Invalid run mode before collection | PASS |
| Review | Invalid artifact directory before collection | PASS |
| Lock | Concurrent collector blocked before fetching | PASS |

## Verified Publication Behavior

### Baseline

- Expected: 576
- Accepted: 576
- Rejected: 0
- Inserted: 576
- Status: published

### T06 — Scalar Rejection

Both scalar rejection scenarios produced:

- Expected: 576
- Accepted: 575
- Rejected: 1
- Inserted: 0
- Changed: 0
- Unchanged: 575
- Current publication cells: 575
- Previous stale cell excluded: 1
- Status: published_with_quarantine
- Quarantine artifact exported successfully.
- Quarantine error codes and JSON pointers verified.
- Original raw values, timestamps and SHA-256 verified.

| Fixture | Error code | JSON pointer |
|---|---|---|
| humidity-150 | humidity_out_of_range | /hourly/relative_humidity_2m/7 |
| null-value | invalid_numeric_type | /hourly/temperature_2m/0 |

Both rejected cells belong to city 104515 (Makkah).

### T07 — Structural and Request Failure

All four scenarios verified:

- Status: failed
- Published timestamp: NULL
- Newly published cells: 0
- Previous 576-cell snapshot preserved.
- Previous publication audit unchanged.
- Verified through an independent database connection.

### T07 — Failure Audit Details

| Fixture | Error code | Field path |
|---|---|---|
| missing-array | invalid_envelope_structure | $.hourly.relative_humidity_2m |
| wrong-units | wrong_unit | $.hourly_units.temperature_2m |
| timestamp-gap | wrong_array_length | $.hourly.time |

- Structural failures identified city 104515.
- Raw response and metadata paths were verified.
- Recorded SHA-256 matched the archived raw response.
- Simulated timeout recorded RequestFailed.
- All four cases preserved the previous publication through
  an independent database connection.

### T09 — Database Failure

- PostgreSQL trigger injected a failure after prior writes.
- Full transaction rollback verified.
- Failed audit recorded separately.
- No partial publication.
- Previous 576-cell snapshot preserved.
- Previous publication audit unchanged.
- Verified through an independent database connection.

### T09 — Export Failure and Retry

- Export failure injected after database publication.
- Publication remained committed.
- Independent database connection verified 576 current cells.
- Retryable export warning recorded.
- Independent export retry succeeded.
- Manifest restored.
- Export warning cleared.
- No republication or additional run created.
- Committed weather snapshot remained unchanged.

## Additional Verification

The final integration suite verified:

- Concurrent collector blocked by advisory lock before fetching.
- Second collector fetch calls: 0.
- Second collector new audit records: 0.
- Running audit visible from another connection before collection.
- No open business transaction during collection.
- Advisory lock released after completion.
- First collector successfully published 576 cells.
- Invalid run mode and artifact directory both stopped the cycle
  before collection or audit creation.

## Final Test Execution

- B05 test suite: 19 passed in 11.14s.
- Regression suite: 79 passed, 28 skipped.
- Regression subtests: 6 passed.
- Regression execution time: 5.17s.
- Evidence command exit code: 0.
- Git diff check: no whitespace errors reported.
- LF/CRLF conversion warnings only.

## Test Environment

- WSL2 Linux environment.
- PostgreSQL 18.7 in a dedicated local Docker container.
- Database: swm_test.
- Loopback port: 55433.
- Synthetic C01 fixtures.
- Approved A03 city reference records.
- Production database was not used.
- No live weather API requests were made.

## Reproduction Instructions

Run from the repository root in WSL2 with the project
Python environment activated and dependencies installed.

### Isolated PostgreSQL Setup

For a fresh disposable test environment only:

```bash
export SWM_B05_TEST_PASSWORD='REDACTED_LOCAL_TEST_PASSWORD'

sudo docker run -d \
  --name swm-b05-test \
  -e POSTGRES_USER=b05_admin \
  -e POSTGRES_PASSWORD="$SWM_B05_TEST_PASSWORD" \
  -e POSTGRES_DB=swm_test \
  -p 127.0.0.1:55433:5432 \
  postgres:18
```

Wait until PostgreSQL is ready:

```bash
sudo docker exec swm-b05-test \
  pg_isready -U b05_admin -d swm_test
```

Initialize a fresh database once:

```bash
sudo docker exec -i swm-b05-test \
  psql -U b05_admin -d swm_test -v ON_ERROR_STOP=1 \
  < sql/001_schema.sql

sudo docker exec -i swm-b05-test \
  psql -U b05_admin -d swm_test -v ON_ERROR_STOP=1 \
  < sql/002_seed_variables.sql
```

If the initialized test container already exists, reuse it.
Do not recreate the container or rerun schema initialization.

The test database must initially contain zero cities,
zero ingestion runs, zero weather values and three
seeded weather variables.

The example password is for the disposable local test
database only. Never use production credentials.

### B05 Integration Tests

```bash
export SWM_B05_INTEGRATION=1
export SWM_B05_TEST_PASSWORD='REDACTED_LOCAL_TEST_PASSWORD'

PYTHONPATH=src python -m pytest \
  tests/test_publication.py -v -s
```

- SWM_B05_INTEGRATION=1 explicitly enables integration tests.
- SWM_B05_TEST_PASSWORD supplies the isolated database password.
- Database integration tests are skipped unless enabled.
- The integration suite uses synthetic fixtures, not live API calls.

### Regression Tests

```bash
unset SWM_B05_INTEGRATION
unset SWM_B05_TEST_PASSWORD

PYTHONPATH=src python -m pytest -q
git diff --check
```

## Review Corrections

1. Settings validation moved before collection and audit creation.
2. Structural failure audit records exact validation details
   and raw response provenance.
3. T06 quarantine evidence, independent T07/T09 verification,
   and concurrent collector lock evidence added.
4. Reproduction commands and isolated database configuration
   documented.

All revised test results are recorded in E-B05-publication.txt.
Final acceptance remains subject to reviewer re-review.

## Evidence

- `docs/evidence/E-B05-publication.txt`

## Handoff Notes

Downstream tasks: A04, B06, C05.

- A04 must integrate the forecast publication lifecycle.
- Collection must occur without an open business transaction.
- Request attempt metadata must be supplied by the collector.
- Database publication must remain independent of artifact
  export success.
- Consumers must use the latest published run and its
  last_seen_run_id to exclude stale rejected cells.

## Verification Limitations

- Skipped regression tests are not counted as passed.
- Timeout and export failures were simulated.
- Dashboard rendering was not tested in B05.
- Final A04 collector integration has not been tested.
- Additional lifecycle paths, including deferred runs and
  publication replay, require further targeted verification.

## Reviewer Decision

- Previous reviewer decision: NEEDS REVISION.
- All four requested corrections implemented.
- Revised integration and regression checks completed.
- Current status: PENDING RE-REVIEW.
- Final reviewer approval: Not yet received.
