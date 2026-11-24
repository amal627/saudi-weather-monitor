# RV-B06 — SQL Analytics Review

## Task Information

- Task: B06
- Owner: Member B
- Assigned reviewer: Member D
- Implementation status: Completed
- Review status: Pending reviewer approval
- Branch: member-b-storage
- Dependency: B05
- Acceptance test: T12

## Implementation Files

- `sql/003_views.sql`
- `sql/checks.sql`
- `tests/test_analytics.py`

## Implemented Requirements

- Latest published forecast selection.
- Exclusion of test runs and stale weather values.
- Enrichment with city and variable metadata.
- Three-hour rolling average using RANGE.
- Consecutive-hour change using LAG.
- Dense ranking with complete comparison coverage.
- Next-24-hour heat summary using the stored run threshold.
- LEFT JOIN coverage for missing cities and variables.
- Saudi local-date daily averages with explicit coverage.
- NULL results for incomplete analytical calculations.
- Read-only verification queries using a consistent snapshot.

## Verification Results

- T12 analytics tests: 13 passed in 1.44s.
- Final regression: 79 passed, 41 skipped,
  6 subtests passed in 5.64s.
- SQL verification: 7 sections passed.
- Invariant checks: 6 checks, zero violations.
- Complete coverage: 576 accepted cells.
- Missing-variable coverage: 528 accepted, 48 rejected.
- All 12 city-variable combinations retained.
- Missing Dammam humidity coverage: 0 of 48 hours.
- Isolated test database cleanup: passed.

## Internal Implementation Findings

These findings were identified during implementation.
They are not findings submitted by Member D.

### B06-R01 — Stored Threshold Contract

- Finding: Initial JSON key differed from A04.
- Resolution: Use `alert_threshold_c` in config_snapshot.
- Environment variable remains `ALERT_THRESHOLD_C`.
- Verification: All 13 analytics tests passed.
- Status: Resolved at contract and synthetic-test level.

### B06-R02 — Synthetic Run Counters

- Finding: Initial synthetic run counters did not
  reflect the inserted fixture values.
- Resolution: Correct fixture counters before
  generating final SQL evidence.
- Verification: Complete and missing coverage
  scenarios passed.
- Status: Resolved.

### B06-R03 — Missing Coverage Groups

- Finding: Grouping existing readings could omit
  a completely missing city-variable combination.
- Resolution: Generate the expected city-variable
  grid and LEFT JOIN available readings.
- Verification: All 12 combinations retained,
  including Dammam humidity with zero available hours.
- Status: Resolved.

## Evidence

- `docs/evidence/E-B06-analytics.txt`

## Limitations and Integration Notes

- All analytical verification used synthetic data.
- Tests ran on isolated PostgreSQL 18.7, swm_test,
  loopback port 55434.
- No production database or live API was used.
- Actual collector-to-analytics integration remains
  to be verified.
- Reviewer should confirm dashboard field compatibility,
  heat ranking semantics, and daily coverage presentation.

## Reviewer Checklist

- [ ] Verify latest published forecast selection.
- [ ] Verify rolling averages and gap handling.
- [ ] Verify hourly changes and dense ranking.
- [ ] Verify stored threshold and next-24-hour window.
- [ ] Verify missing-data and coverage behavior.
- [ ] Verify local daily averages.
- [ ] Verify dashboard compatibility.
- [ ] Review T12 and regression evidence.

## Reviewer Decision

- Reviewer: Member D
- Decision: Pending
- Review date: Pending
- Reviewer findings: Pending

No reviewer approval is claimed in this document.

---

## External Review Corrections

- Task: B06
- Implementer: Member B
- Assigned reviewer: Member D
- Correction date: 2026-11-25
- Previous implementation commit:
  `4b2914fb9a07ff044f8d3c6526c12b06cd3bebb9`
- Implementation status: Corrections completed and locally verified.
- Review status: Pending independent re-review.

### R1 - Dashboard Reader Permissions

**Reviewer finding:** The analytical views are created after
the original reader permissions are configured.

**Correction:** Added explicit SELECT grants for swm_reader
on all four analytical views in sql/003_views.sql.

**Verification:**
- Views created by b06_admin.
- Actual TCP login authenticated as swm_reader.
- SELECT queries succeeded on all four views.
- SELECT privileges confirmed for all four views.
- INSERT, UPDATE and DELETE privileges on weather_values
  confirmed absent.

**Limitation:** Reader access was verified against the exact
deployed views in an empty isolated database.

**Implementer status:** Resolved locally; pending re-review.

### R2 - Geographic Reference Provenance

**Reviewer finding:** Forecast provenance does not identify
the source of the geographic city reference.

**Correction:** Added four fields to v_weather_enriched:
- geo_run_id
- geo_retrieved_at
- geo_raw_path
- geo_raw_sha256

The geographic fields are sourced from cities and remain
separate from forecast provenance.

**Verification:** The geographic provenance integration test
passed, including distinct source paths, hashes, run IDs
and missing geographic provenance.

**Implementer status:** Resolved locally; pending re-review.

### R3 - Local Daily Maximum and Coverage

**Reviewer finding:** Daily analytics did not expose the
maximum available value for each local day.

**Correction:** Added daily_max_available and daily_max_status
to v_daily_analytics.

Updated checks.sql and test_analytics.py to verify maximum
values and complete, partial and missing coverage.

**Verification:**

| Scenario | Available hours | Maximum | Status |
|---|---:|---:|---|
| First local day | 21 | 20 | partial |
| Full local day | 24 | 44 | complete |
| Last local day | 3 | 47 | partial |
| Complete temperature | 24 | 41 | complete |
| Incomplete humidity | 23 | 60 | partial |
| Missing apparent temperature | 0 | NULL | missing |

Both new SQL invariant checks reported zero violations.

**Implementer status:** Resolved locally; pending re-review.

### R4 - PostgreSQL 17 and Reproducible Evidence

**Reviewer finding:** Original T12 verification used
PostgreSQL 18.7 instead of the required PostgreSQL 17.

**Correction:** Created an isolated PostgreSQL 17.12 test
environment and updated the B06 fixture to enforce major
version 17.

Updated E-B06 with initialization commands, reader access
verification, test commands, observed results, implementation
hashes and reproducible SQL verification instructions.

**Observed results:**

| Verification | Result |
|---|---|
| PostgreSQL version | 17.12 |
| T12 integration | 14 passed in 1.73s |
| SQL synthetic readings | 576 |
| SQL invariants | 8 passed, zero violations |
| Documented SQL reproduction | PASS |
| Project regression | 79 passed, 42 skipped |
| Regression subtests | 6 passed |
| Regression duration | 5.52s |
| Synthetic data rollback | PASS |

The skipped integration tests require separate activation.
The B06 integration suite was executed separately.

**Implementer status:** Resolved locally; pending re-review.

## Revised Implementation Files

- sql/003_views.sql
- sql/checks.sql
- tests/test_analytics.py
- docs/evidence/E-B06-analytics.txt
- docs/evidence/RV-B06.md

## Revised Evidence and Limitations

Execution evidence: docs/evidence/E-B06-analytics.txt

The original PostgreSQL 18.7 results are retained as historical
evidence. Revised PostgreSQL 17.12 results supersede them.

All verification used an isolated local test database and
synthetic data. No production database or live API was used.

The production view definitions retain the production-only
filter. Test-only filters were adapted in memory.

The geographic migration and reader role must be installed
before deploying the analytical views.

## Re-review Decision

All four external review findings have been addressed and
locally verified by the implementer.

Independent reviewer decision: PENDING.

No reviewer approval, final acceptance or sign-off is claimed.
