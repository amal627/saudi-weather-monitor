# RV-B05 — Atomic Publication and Run Audit

## Task Information

- Project: Saudi Weather Monitor
- Task: B05
- Owner: Member B
- Reviewer: Member A
- Dependencies: B04, C03, A02
- Implementation status: Completed
- Review status: Pending reviewer approval

## Implementation Outputs

- `src/weather_project/db.py`
- `src/weather_project/manifest.py`
- `tests/test_publication.py`
- `docs/evidence/E-B05-publication.txt`

## Implementation Summary

- Session-level advisory lock for forecast collection.
- Committed running audit record before collection.
- Atomic publication of accepted cells and publication marker.
- Separate failure audit after transaction rollback.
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

### T07 — Structural and Request Failure

All four scenarios verified:

- Status: failed
- Published timestamp: NULL
- Newly published cells: 0
- Previous 576-cell snapshot preserved.
- Previous publication audit unchanged.

### T09 — Database Failure

- PostgreSQL trigger injected a failure after prior writes.
- Full transaction rollback verified.
- Failed audit recorded separately.
- No partial publication.
- Previous 576-cell snapshot preserved.
- Previous publication audit unchanged.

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

Earlier isolated database smoke checks verified:

- Concurrent collector blocked by advisory lock.
- Running audit visible from another connection.
- No open business transaction during collection.
- Advisory lock released after completion.

## Final Test Execution

- B05 test suite: 16 passed in 10.60s.
- Regression suite: 79 passed, 25 skipped.
- Regression subtests: 6 passed.
- Regression execution time: 5.21s.
- Git diff check: no whitespace errors reported.

## Test Environment

- WSL2 Linux environment.
- PostgreSQL 18.7 in a dedicated local Docker container.
- Database: swm_test.
- Loopback port: 55433.
- Synthetic C01 fixtures.
- Approved A03 city reference records.
- Production database was not used.
- No live weather API requests were made.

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

- Status: PENDING
- Reviewer approval: Not yet received.
- Reviewer comments: Pending.
