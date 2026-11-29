D03 - dashboard filters, auto-refresh, API-counter evidence (review round 2)
Final commit: 0071a5caed27e0cdcf7ce9037a43b1f488423453 (branch member-b-storage), see commit.txt
Tests at the final commit: PYTHONPATH=src python -m pytest -q tests/test_dashboard_d03.py -> 35 passed (E-D03-pytest.txt)

The refresh experiment below ran at commit 146bd60a03cb5393ce1357b3d7d3cdf2681c4d7d. The final commit changes only scripts/d03_fixture.py (cleanup also checks the recorded database name and reference hour before any delete) and tests/test_dashboard_d03.py (tests for that). dashboard/app.py, scripts/verify_d03_refresh.py and the connection monitor are unchanged since 146bd60.

Refresh experiment (test database swm_test, synthetic runs, dashboard opened on Run A and left in the same tab, no F5, no filter change):
- Run A = 17, Run B = 18.
- B publish completed at 2026-11-29 09:01:16 (writer record: E-D03-publish-record.json).
- B first visible in the database 0.7 s later; the open dashboard showed Run ID 18 at its refresh of 09:01:43, 27 s after the publish (E-D03-refresh-after-run18.png).
- Same city and hour: Jeddah, 2026-11-29 08:00, temperature 33 (Run 17, E-D03-refresh-before-run17.png) -> 38 (Run 18).
- Counters, identical before / published / after refresh (E-D03-api-counter.txt):
  fixture counter (synthetic test data, not observed requests) 4 / 4 / 4
  observed weather-service connection attempts from the Streamlit process 0 / 0 / 0 (E-D03-net-attempts.log, explained in E-D03-net-note.txt)

Filter screenshots: E-D03-filter-1/2/3 were taken on Run 15 with the same dashboard code; filters: Jeddah 24 h, Jeddah + Makkah 48 h, empty selection.

Paths: dashboard/app.py, dashboard/d03_test_source.py, scripts/d03_fixture.py, scripts/d03_net_monitor.py, scripts/d03_run_dashboard.py, scripts/verify_d03_refresh.py, tests/test_dashboard_d03.py, evidence/E-D03-*.
Passwords and connection settings are not included; they stay on the author's machine.
Review record: docs/evidence/RV-D03.md (reviewer Wasan, Accepted 2026-11-29, version 0071a5c)
