# D04 — Heat, freshness and coverage

Owner: D · Reviewer: B · Depends on: D03 (`dashboard/app.py`), D02 (`load_dashboard_snapshot`), B06 (`v_city_summary`, `v_hourly_analytics`)
Covers: R4 · P4 · REQ-09/10/16 · T12 (heat and rank) · T06 (dashboard view of the quarantined cell)

> Educational project indicator; adjustable; not an official warning or a health limit. Values are model forecasts, not station measurements.

## 1. Indicator definitions

### Heat alert (from `v_city_summary`)

| Indicator | Definition (source) | When data is missing |
|---|---|---|
| Window | `valid_at > reference_hour` and `<= reference_hour + 24h` | — |
| Threshold | `config_snapshot.alert_threshold_c` of the same run (written by A04 `collect_once`) | `threshold_available = false` → "No threshold", no hours, no rank |
| Variable | `alert_variable_id = 1` (`temperature_2m`) | — |
| Exceedance | `value > threshold` (strictly above) | — |
| Coverage | `available_hours/24`, temperature only | shown as is |
| Hours above threshold | `hot_hours`, only when 24/24 and a threshold exist | "Not available", never 0 |
| First exceedance | `first_exceedance`, shown in Asia/Riyadh time | "Not available" |
| Max temperature | `max_temperature` of available readings | labelled "(partial)" |
| City rank (24 h) | `city_rank` = DENSE_RANK of `hot_hours`; ties share a rank | hidden unless all 4 cities are comparable |
| Last retrieval | max `retrieved_at` of the snapshot's weather rows, else `published_at` | — |
| Freshness | Fresh ≤ 1.5 × 3600 s, Delayed ≤ 3 × 3600 s, Stale beyond (project choice). Our retrieval time, not the model issue time | — |

### City ranking by hour (from `v_hourly_analytics`)

For one hour and one variable (temperature, humidity or apparent temperature), the rank is DENSE_RANK by value, highest = 1, with equal values sharing a rank. It is shown only when all four cities have a reading for that hour and variable (`ranking_complete`). Otherwise every city in that hour shows "—" and the row shows `3/4` cities. The dashboard lists the next 24 hours by default and all 48 hours on request.

### Publication coverage (run counters vs. snapshot)

- Cells in the publication: rows of the snapshot (`v_weather_enriched`) out of `expected_cells` (576).
- Quarantined cells: `rejected_cells` of the run.
- Per variable: cells out of 192 (4 cities × 48 h), with the missing city and hour listed.
- A rejected cell is never filled with an older value. Its reason and JSON pointer belong to the quality screen (D05).
- The dashboard warns if the counters disagree with the snapshot (accepted ≠ cells shown, expected ≠ accepted + rejected, missing ≠ rejected).

Humidity is not part of the heat result. In the T06 case (RH = 150% quarantined) the publication has 575/576 cells and humidity 191/192, while temperature stays 24/24 for every city.

`dashboard/heat.py` does not recompute the views. It checks the rows before display. A row from another run, a rank that disagrees with the values, a rank shown for fewer than 4 cities, a first exceedance outside the window, or `max > threshold` with 0 hours raises `HeatContractError`, and the page shows an error instead of a misleading number.

## 2. Integration (in `dashboard/app.py`)

`show_heat_section(snapshot, selected_run)` is called right after the run caption. It reads `city_summary`, `hourly` and `weather` from the same D02 snapshot (one READ ONLY REPEATABLE READ transaction), so it opens no new transaction and sends no HTTP requests. Sections: Heat Alert, Publication Coverage, City Ranking by Hour (variable selector and 24 h / 48 h choice).

## 3. Reproducing the three scenarios (disposable database only)

B06 views read only `is_test = FALSE` runs, so the scenarios run in a separate container `swm-d04-scratch` (port 55440), never in `swm` or `swm_test`. Every SQL file refuses to run on those two names.

```bash
scripts/d04_scratch.sh start
scripts/d04_scratch.sh scenario complete      # writes evidence/E-D04-sql-complete.txt
scripts/d04_scratch.sh scenario incomplete    # writes evidence/E-D04-sql-incomplete.txt
scripts/d04_scratch.sh scenario t06           # writes evidence/E-D04-sql-t06.txt
scripts/d04_scratch.sh dashboard t06          # prints the command that opens the dashboard on that database
scripts/d04_scratch.sh stop                   # removes swm-d04-scratch only
```

No password is stored in the repository. On first use the script generates random passwords into a local file outside the repository (`~/.config/swm-d04/scratch.env`, mode 600; another path can be set with `D04_SCRATCH_ENV`). The path is resolved first (relative paths, `~`, `..` and symbolic links), and the script stops before creating any file or folder if it points inside the repository. The `dashboard` command prints a line that reads the password from that file when it runs, so the password is never printed.

Evidence is tied to the code that produced it. A scenario refuses to write `evidence/E-D04-sql-<scenario>.txt` while `sql/`, `tests/`, `scripts/` or `dashboard/` have uncommitted changes, and each log records the full commit ID with the note "committed, no local changes". `D04_ALLOW_DIRTY=1` allows a trial run whose log is marked "UNCOMMITTED CHANGES - NOT EVIDENCE".

Each scenario builds a fresh database `swm_d04_<scenario>` from `sql/001_schema.sql`, `sql/002_seed_variables.sql`, `sql/migrations/002_city_provenance.sql`, `sql/003_views.sql` and `tests/d04_seed_scratch.sql`. It then applies its scenario file and runs the B06 view plus `sql/checks_d04_heat.sql` for the scenario's run.

| Scenario | SQL applied after the seed | run_id | Expected |
|---|---|---|---|
| complete | — | 2 | Riyadh 12 h, first 13:00Z (4:00 PM); Makkah 3 h, first 01:00Z (4:00 AM); Jeddah, Dammam 0 h; 24 h rank 1/2/3/3; 576/576 cells; 0 hidden rank hours; rank_mismatches 0 |
| incomplete | `tests/d04_scenario_incomplete.sql`: a new run re-sees every cell except Makkah temperature at 05:00Z | 3 | Makkah 23/24, hot hours and first exceedance NULL / "Not available", 24 h rank hidden for all cities; temperature 191/192, 575/576 cells, rejected 1; temperature rank hidden at 05:00Z (8:00 AM) only; rank_mismatches 0 |
| t06 | `tests/d04_scenario_t06_humidity.sql`: same mechanism, Makkah humidity at 07:00Z (pointer `/hourly/relative_humidity_2m/7`, as in E-B05) | 3 | 575/576 cells, 1 quarantined, humidity 191/192 (Makkah 10:00 AM), temperature 192/192 and heat 24/24 for every city with ranks 1/2/3/3; humidity rank hidden at 07:00Z only; no humidity value above 100; rank_mismatches 0 |

To apply the incomplete case by hand on a freshly seeded database instead of the script, use `docker exec -i swm-d04-scratch psql -U postgres -d <db> < tests/d04_scenario_incomplete.sql`. The file refuses to run twice.

Unit tests (no network, no database): `python3 -m unittest tests.test_heat -v`, 23 tests.

## 4. Evidence E-D04

- `E-D04-unittest.txt`: unit tests at the delivered commit (recorded by the release script).
- `E-D04-sql-complete.txt`, `E-D04-sql-incomplete.txt`, `E-D04-sql-t06.txt` (recorded by the release script at the delivered commit): B06 view output, independent heat summary, hourly ranks, rank comparison with the view and publication coverage for the scenario's run.
- `E-D04-heat-complete.png`, `E-D04-heat-incomplete.png`: heat section, complete and Makkah 23/24.
- `E-D04-rank-incomplete.png`: City Ranking by Hour, temperature, rank hidden at 8:00 AM.
- `E-D04-expected-observed.csv`: expected vs. dashboard vs. SQL for every number.
- Shared T06 evidence: `E-T06-dashboard-humidity-150.png` (Publication Coverage 575/576, 1 quarantined, humidity 191/192 at Makkah 10:00 AM) and `E-T06-dashboard-heat-24of24.png` (heat table, every city 24/24).

## 5. Delivery bundle (cleaned history, evidence recorded at the delivered commit)

`scripts/d04_release_bundle.sh` (Docker must be running):

1. Asks for each value to remove, with hidden input and an empty line to finish: the old B05 test password and the two fixed scratch passwords of earlier D04 versions.
2. Clones `member-d-d04` into a temporary folder outside the repository and replaces those values with `REDACTED_LOCAL_TEST_PASSWORD` in every file and commit message of that copy. This covers `docs/evidence/RV-B05.md` and old versions of `scripts/d04_scratch.sh`.
3. In the cleaned copy, runs the unit tests and the three scenarios, so `E-D04-unittest.txt` and the three `E-D04-sql-*.txt` logs record the delivered commit. It checks that each log names that commit and shows 0 rank mismatches, then commits the logs.
4. Writes `member-d-d04.bundle` to the output folder (default `~/Desktop/D04`, never inside the repository). It then searches every object and the full history of the bundle for the removed values and for the local scratch passwords, and fails unless all counts are 0.

The working repository is not rewritten. Cleaning changes the commit IDs of the whole branch, including B's and A's commits, in the delivery copy only. The final integrated release (I05/I07) needs the same clean-up, or B's source `RV-B05.md` should be corrected so the value does not return.

## 6. Notes for review (B06 / C01 / C05 / D02)

- All four B06 views select only `is_test = FALSE` runs. In `swm_test`, where the fixture runs are `is_test = true`, `v_city_summary` and `v_hourly_analytics` return 0 rows. This is why the D04 scenarios, including the T06 dashboard view, use a disposable non-test database.
- The C01 `baseline.json` fixture never exceeds 40 °C (max 36.5 °C, 0 hours), so it cannot prove "12 hours". The D04 scenarios are declared synthetic data.
- `v_city_summary` has no retrieval-time column, so freshness comes from the weather rows of the same snapshot.
