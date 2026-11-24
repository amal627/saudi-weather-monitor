# E-B04 — Upsert and Recollection Evidence

## Execution environment

- Database: swm_test
- PostgreSQL: 18.7
- Integration Python: Windows Python 3.13.17
- Regression Python: WSL Python 3.14.4
- pytest: 9.2.0
- Data: isolated synthetic fixtures
- Production database: not modified
- Test transactions: rolled back

## Verified scenarios

| Scenario | Run IDs | Inserted | Changed | Unchanged |
|---|---|---:|---:|---:|
| Initial insertion | 37 | 576 | 0 | 0 |
| Same acquisition replay | 38 | 0 | 0 | 0 |
| New acquisition, same values | 39, 40 | 0 | 0 | 576 |
| One changed value | 41, 42 | 0 | 1 | 575 |
| Shifted window | 44 | 12 | 0 | 564 |
| Writer initial insertion | 56 | 576 | 0 | 0 |
| Writer changed value | 57 | 0 | 1 | 575 |

- Shifted window: 588 historical keys, 576 current keys.
- Older acquisition: run 46 rejected.
- Conflicting acquisition: run 48 rejected.
- Reordered replay: accepted without changes.
- Modified published replay: rejected.
- Incomplete published replay: rejected.
- Conflicting raw path: rejected.
- Replay after newer acquisition: no overwrite.
- Wrong database mode: rejected.

## SQL before and after

Effective role: swm_writer

Query:

    SELECT value, first_seen_run_id,
           last_seen_run_id, last_changed_run_id,
           first_seen_at, last_seen_at, last_changed_at
    FROM public.weather_values
    WHERE city_id = 104515
      AND variable_id = 1
      AND valid_at = '2026-01-01T00:00:00Z';

Observed results, normalized to UTC:

| Field | Before | After |
|---|---|---|
| value | 30.0 | 31.0 |
| first_seen_run_id | 56 | 56 |
| last_seen_run_id | 56 | 57 |
| last_changed_run_id | 56 | 57 |
| first_seen_at | 2026-01-01T00:00:00Z | 2026-01-01T00:00:00Z |
| last_seen_at | 2026-01-01T00:00:00Z | 2026-01-01T00:20:00Z |
| last_changed_at | 2026-01-01T00:00:00Z | 2026-01-01T00:20:00Z |

Total keys after update: 576.

The original SQL output displays Asia/Riyadh timestamps.
The timestamps above represent the same instants in UTC.

## Test results

- B04 integration: 14 passed in 6.00s.
- Existing regression suite: 73 passed in 2.80s.
- Additional subtests: 6 passed.
- Both successful executions returned exit code 0.
- Combined successful tests: 87, plus 6 subtests.

## Limitations and implementation decisions

- Windows full-suite collection failed because fcntl
  is unavailable on Windows.
- Existing tests were therefore executed under WSL.
- Database integration was executed under Windows
  because WSL could not reach Windows PostgreSQL.
- Writer permissions were verified using SET LOCAL ROLE,
  not a separate writer login.
- Synthetic acquisition timestamps were preserved.
- Run IDs are test evidence from rolled-back transactions.
- Replay protection stores a deterministic SHA-256
  fingerprint in manifest.b04_batch_sha256.
- B05 must preserve this fingerprint when finalizing
  the manifest and atomic publication transaction.
- Full publication orchestration remains B05 scope.
- Independent reviewer approval is pending.

## Supporting evidence

- docs/evidence/E-B04-tests.txt
- docs/evidence/E-B04-regression.txt
