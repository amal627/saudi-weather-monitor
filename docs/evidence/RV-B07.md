# RV-B07 — Lineage and Storage Tradeoffs

## 1. Task identification

- Task: B07
- Phase: M3
- Implementer: Member B
- Reviewer: Member D
- Dependencies: B06 and A03
- Acceptance test: T14
- Rubric alignment: R4, R6, P2, P3
- Implementation status: Completed
- Independent T14 reproduction: PASS (Amal Mustafa).
- Package review by Alaa: Pending.
- Approval status: Pending

## 2. Implementation scope

- Column-level lineage for 51 base-table columns.
- Column-level lineage for 76 columns across four SQL views.
- Total documented mappings: 127.
- Separate forecast and geographic provenance.
- Verified raw archive paths, SHA-256 hashes and JSON pointers.
- Request and manifest identity verification.
- Forecast cell tracing.
- Hourly, heat and daily aggregate tracing.
- Explicit aggregate formulas, windows and coverage.
- Read-only REPEATABLE READ snapshot capture.
- Historical reconstruction limitations.
- Local files versus PostgreSQL storage tradeoffs.
- Archive path security and test isolation.

## 3. Implementation files

- docs/column-lineage.json
- docs/storage-decisions.md
- src/weather_project/lineage.py
- tests/test_lineage.py

## 4. Verification results

| Verification | Result |
|---|---|
| B07 lineage tests | 62 passed |
| B06 analytics tests | 14 passed |
| B05 publication tests | 19 passed |
| Full regression execution | 168 passed, 15 skipped |
| Failed tests | 0 |
| T14 end-to-end snapshot | PASS |
| Snapshot forecast cells | 576/576 |
| Geographic references | 4/4 |
| SQL view run consistency | PASS |
| Archived raw SHA-256 | 8/8 PASS |
| Exported archive files | 24/24 PASS |
| Aggregate reconstruction | PASS |
| Database cleanup | PASS |

All database fixtures were synthetic.
The real production database was not used.

## 5. T14 reproducible sample

- City ID: 104515
- Variable ID: 1
- Forecast hour: 2026-01-01T02:00:00+00:00
- Forecast run ID: 2
- Geographic bootstrap run ID: 1
- Forecast JSON pointer: /hourly/temperature_2m/2
- Geographic JSON pointer: /results/1
- Raw forecast value: 32
- Displayed value: 32.0 degrees Celsius

Forecast SHA-256:

f08ccd2920c09d437accddbe436ab1d2d1e891243e76fcffc50218490f676f86

Geographic SHA-256:

466110ad399eba8927a92cb8363085b64582b8deb3d1b2140e47a04c35521a6d

Moving average contributing values:

- 00:00 UTC: 30.0
- 01:00 UTC: 31.0
- 02:00 UTC: 32.0

Formula: (30.0 + 31.0 + 32.0) / 3

- Reconstructed result: 31.0
- Trace result: 31.0
- SQL result: 31.0
- Coverage: 3/3

## 6. Evidence files

- E-B07-tests.txt
- E-B07-trace.json
- E-B07-sql.txt
- E-B07-verification.txt
- E-B07-T14-reproduction.md
- B07-T14-amal.log
- E-B07-synthetic-archive/

The archive contains eight raw responses, eight request
records and eight response metadata records.

## 7. Reviewer D verification checklist

- [ ] Verify the 127 column mappings against the schema and views.
- [ ] Verify the forecast business key and selected run.
- [ ] Locate the archived forecast response.
- [ ] Independently calculate its SHA-256.
- [ ] Resolve the forecast JSON pointer.
- [ ] Confirm the raw value, displayed value and unit.
- [ ] Verify the separate geographic source and bootstrap run.
- [ ] Verify all three moving average contributing cells.
- [ ] Recalculate the moving average and compare with SQL.
- [ ] Review aggregate coverage and missing-cell behavior.
- [ ] Review archive path protection.
- [ ] Review historical reconstruction limitations.
- [ ] Review storage tradeoffs.
- [ ] Confirm the trace interface for D05 and I01.
- [ ] Record review findings and final decision.

## 8. Known limitations and review notes

- B04: 15 integration tests were not rerun because the
  configured local database and isolated T13 environment
  were unavailable.
- Skipped tests are not counted as passed.
- The end-to-end snapshot test used an isolated PostgreSQL
  container with simulated production-mode synthetic fixtures.
- No real production database or live forecast collection
  was used for this verification.
- Concurrent publication during snapshot capture was not
  exercised by the B07 end-to-end test.
- A03 approval is documented in the team record at commit 6f3c284, as confirmed by the reviewer.
- Final interface coordination with Member D remains pending.
- Amal Mustafa independently reproduced T14 successfully.
- Independent tested commit: 97de7c57101e85e88f618afc5ffe04d592e20665.
- Independent test result: 1 passed in 0.44s.
- Independent test evidence: B07-T14-amal.log.

## 9. Reviewer decision

Reviewer: Member D

Decision: PENDING

Review findings: To be completed by the reviewer.

Approval: Not yet granted.

## 10. Review correction retest

- Tested commit: 179896da90627a598744c6d75d38bbc8e24cc2cf
- Test date (UTC): 2026-11-25T20:33:42Z
- B07 full test suite: 62 passed in 3.92s.
- Failed tests: 0.
- Skipped tests: 0.
- T14 end-to-end snapshot: PASS.
- SQL comparison: PASS.
- PostgreSQL: 17.12, isolated synthetic database.
- Database cleanup: 0 cities, 0 runs, 0 cells.
- Tracked working tree: clean before and after testing.
- Test evidence: E-B07-tests.txt.
- Reproduction instructions: E-B07-T14-reproduction.md.
- Retest used the existing isolated PostgreSQL container.
- Fresh container provisioning was not repeated during this retest.
- Independent T14 reproduction by Amal: PASS.
- Package review by Alaa and final approval remain pending.
