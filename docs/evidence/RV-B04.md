# B04 final review record

Status: **Approved**.

| Review item | Record |
| --- | --- |
| Task lead | Shaden Abdlgader |
| Reviewer | Amal Mustafa |
| Reviewed revision | `59b2ee8f50c305a0bcfe66b9776d4e782e79e9a0` on `member-b-storage`. Verified bundle `member-b04-final.bundle`. Its history includes the approved B03 revision. |
| Reviewed implementation | `src/weather_project/db.py`, `sql/007_upsert.sql`, and `tests/test_database.py`. The upsert preserves first-seen lineage, advances last-seen for newer accepted captures, and advances last-changed only when the forecast value changes. |
| T02–T05 | Replaying the same acquisition left the stored snapshot unchanged. A two-degree revision changed one value and advanced last-seen for all 576 cells. A newer acquisition with the same values preserved last-changed for all 576 cells. Shifting the window by one hour added 12 keys, yielding 588 historical keys and 576 in the current window. |
| T13 | The submitted integration log shows that a modified test batch was rejected by an isolated PostgreSQL database named `swm`. All 576 weather rows and the ingestion-run records remained unchanged. The integration tests also verified rejection of older and conflicting captures. |
| E-B04 and corrections verified | `E-B04-upsert.md`, `E-B04-tests.txt`, and `E-B04-regression.txt` record SQL results, run IDs, counters, 15 passing integration tests, and 73 passing regression tests with six passing subtests. `RV-B04.md` documents how to reproduce the runs and matches the final test counts and database targets. |
| Review decision | Amal Mustafa approved the B04 handoff at commit `59b2ee8` on 2026-11-24. |

The reviewed revision identifies the accepted handoff. Original execution references
map to published history through the [revision map](../history/commit-id-map.csv).
The [project review log](../review-log.md) records the decision and review scope.
