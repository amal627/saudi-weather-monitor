# D04 — Heat, freshness and coverage

Owner: D · Reviewer: B · Depends on: D03 (`dashboard/app.py`), D02 (`load_dashboard_snapshot`), B06 (`v_city_summary`)
Covers: R4 · P4 · REQ-09/10/16 · T12 (heat part)

> Educational project indicator; adjustable; not an official warning or a health limit. Values are model forecasts, not station measurements.

## 1. Indicator definitions

| Indicator | Definition (source) | When data is missing |
|---|---|---|
| Window | `valid_at > reference_hour` and `<= reference_hour + 24h` (B06 view) | — |
| Threshold | `config_snapshot.alert_threshold_c` of the same run (written by A04 `collect_once`) | `threshold_available = false` → "No threshold", no hours, no rank |
| Variable | `alert_variable_id = 1` (`temperature_2m`) | — |
| Exceedance | `value > threshold` (strictly above) | — |
| Coverage | `available_hours/24`, temperature only | shown as is |
| Hours above threshold | `hot_hours`, only when 24/24 and a threshold exist | "Not available", never 0 |
| First exceedance | `first_exceedance`, shown in Asia/Riyadh time | "Not available" |
| Max temperature | `max_temperature` of available readings | labelled "(partial)" |
| Rank | `city_rank` = DENSE_RANK of `hot_hours`; ties share a rank | hidden unless all 4 cities are comparable |
| Last retrieval | max `retrieved_at` of the snapshot's weather rows, else `published_at` | — |
| Freshness | Fresh ≤ 1.5 × 3600 s, Delayed ≤ 3 × 3600 s, Stale beyond (project choice). Our retrieval time, not the model issue time | — |

Humidity is not part of the heat result: in the RH=150% case coverage is 575/576 overall, while temperature stays 24/24.

`dashboard/heat.py` does not recompute the view. It checks the rows before display. A row from another run, a rank that disagrees with `hot_hours`, a first exceedance outside the window, or `max > threshold` with 0 hours raises `HeatContractError`, and the page shows an error instead of a misleading number.

## 2. Integration (done in `dashboard/app.py`)

`show_heat_section(snapshot, selected_run)` is called right after the run caption. It reads `snapshot["city_summary"]` and `snapshot["weather"]` from the same D02 snapshot, so it opens no new transaction and sends no HTTP requests.

**To confirm in D02's `dashboard_data.py`:** the key name `city_summary` (taken from E-D02's view counts) and whether weather rows include `retrieved_at`. If they don't, freshness falls back to `published_at`. If the key differs, change one line in `show_heat_section`.

## 3. Verification

1. Unit tests, no network or DB: `python -m unittest tests.test_heat -v` (15 tests).
2. Real views on a disposable database. B06 views only read `is_test = FALSE` runs, so `tests/d04_seed_scratch.sql` creates non-test runs and refuses to run on `swm` or `swm_test`:
   ```bash
   docker exec swm-db createdb -U swm_admin swm_d04_scratch
   for f in sql/001_schema.sql sql/002_seed_variables.sql sql/migrations/002_city_provenance.sql sql/003_views.sql tests/d04_seed_scratch.sql; do
     docker exec -i swm-db psql -U swm_admin -d swm_d04_scratch -v ON_ERROR_STOP=1 < "$f"; done
   docker exec -i swm-db psql -U swm_admin -d swm_d04_scratch -c "SELECT * FROM v_city_summary ORDER BY city_id"
   docker exec -i swm-db psql -U swm_admin -d swm_d04_scratch -v run_id=2 < sql/checks_d04_heat.sql
   docker exec swm-db dropdb -U swm_admin swm_d04_scratch   # after saving the outputs
   ```
   Expected: Riyadh 12 h with first exceedance at 2026-01-01 13:00Z (4:00 PM Riyadh); Makkah 3 h; Jeddah and Dammam 0; ranks 1, 2, 3, 3. Both queries must agree.
3. Reviewer B (RV-D04) runs `sql/checks_d04_heat.sql` on the run ID shown on the dashboard and compares every number.

## 4. E-D04 evidence

- `screenshots/E-D04_T12_<utc>_heat-complete.png` and `..._heat-incomplete.png`.
- `queries/E-D04_T12_expected-observed.csv`: view output, independent SQL output and UI values for the same run.
- `tests/E-D04_unittest_<short-commit>.txt`.

```csv
evidence_id,task_id,test_id,run_id,data_class,city,threshold_c,metric,expected,observed_ui,observed_sql,result,reviewer
E-D04,D04,T12,<run_id>,synthetic_test,Riyadh,40,hot_hours,12,,,pending,B
E-D04,D04,T12,<run_id>,synthetic_test,Riyadh,40,first_exceedance_utc,2026-01-01T13:00Z,,,pending,B
E-D04,D04,T12,<run_id>,synthetic_test,Makkah,40,status_with_23_readings,incomplete,,,pending,B
```

## 5. Notes for review (B06 / C01 / D02)

- All four B06 views select only `is_test = FALSE` runs. In `swm_test`, where the fixture runs are `is_test = true`, `v_city_summary` returns 0 rows (verified in a scratch database). D04 is therefore checked on a disposable non-test database, as above.
- The C01 `baseline.json` fixture never exceeds 40 °C (max 36.5 °C, 0 hours), so it cannot prove "12 hours". The D04 scenario in `d04_seed_scratch.sql` is a declared synthetic case.
- `v_city_summary` has no retrieval-time column, so freshness comes from the weather rows of the same snapshot.
