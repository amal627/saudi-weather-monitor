# Question Bank and Defence — Saudi Weather Monitor

| | |
| --- | --- |
| Task | D07 (used in I06) |
| Criteria | P6, REQ-02, G9 |
| Evidence | E-D07 (`evidence/E-D07/`) |

The answers are concepts to explain in our own words, not text to memorise. Every number comes from the submitted evidence (report D06, E-I01, E-I02, E-I03, E-D04, E-D05). Synthetic data is marked as synthetic.

**Members:** Amal Mustafa (A: sources, collection, containers) · Shaden Abdlgader (B: database, transformation, analytics, lineage) · Wasan Majed (C: quality, tests, evidence) · Alaa Marshad (D: dashboard, integration, presentation)

## How to use it

- **"Asked first"** is always a member who does **not** own the topic. That is what P6 measures.
- **Rehearsal 1:** each member asks a teammate about a part she doesn't own. If she can't answer, the owner explains from the code or the evidence, and the teammate repeats the explanation in her own words.
- **Rehearsal 2:** random questions (`shuf -i 1-55 -n 12`). Gaps go into E-D07.
- **During the discussion:** the person asked answers first. A teammate adds one specific point afterwards, never "let me answer that".
- **If we don't know:** "We didn't test that case; what we do know is …". No guessing.

---

## 1. Objective and architecture (P1)

| # | Question | Short answer | Where we show it | Owner | Asked first |
| --- | --- | --- | --- | --- | --- |
| 1 | What problem does the project solve? | Which of Makkah, Jeddah, Riyadh and Dammam has more forecast hours above 40 °C in the 24 hours after the reference hour, when the first exceedance is, and whether the comparison rests on complete, fresh data. | Slide 1, dashboard | Alaa | Amal |
| 2 | Walk one value through the four stages. | Generation: Open-Meteo's models produce the forecast. Ingestion: the collector saves the bytes and SHA-256 before any parsing. Transformation: Pydantic, then long format, then an upsert in one transaction. Serving: a view, then Streamlit as the reader role. | Slide 4, step 4 | Amal + Shaden | Wasan |
| 3 | Where is generation in your project? | At the source, not in our system: numerical models (Best Match includes DWD ICON, NOAA GFS and ECMWF IFS) and the GeoNames reference. We don't create readings. | Slide 3 | Amal | Alaa |
| 4 | Are the forecasts measurements? | No. They are model output with a `valid_at` time. We don't check them against weather stations, and the report says so in its limitations. | Slide 10 | Amal | Shaden |
| 5 | Why no cloud? | The instructor asked us to minimise cloud use and cost. The database, dashboard and collector all run on Amal's laptop; the internet is used only for the API. The cost: the laptop must stay on, and we need a local backup. | Slide 4 | Amal | Wasan |
| 6 | Why three containers and one image? | The collector and dashboard share the same code, so one image (`swm-app:a05`) with two commands means fewer builds and no drift. The database runs `postgres:17-bookworm`, pinned by digest. | Step 1 | Amal | Alaa |
| 7 | Why not Airflow or Compose? | The workload is 4 requests and one transaction per hour. A sequential loop protected by an advisory lock covers scheduling, ordering, retries and recovery. Airflow would add a scheduler, a metadata database and workers for no gain. The cost: monitoring is run records, logs and the quality screen. | Report 3.1 | Amal | Shaden |

## 2. Source and collection (R1, P2)

| # | Question | Short answer | Where we show it | Owner | Asked first |
| --- | --- | --- | --- | --- | --- |
| 8 | How many requests a day, and what are the limits? | 4 cities × 24 = 96 requests, at most 288 if every request needed 3 attempts. Provider limits: under 600/minute, 5,000/hour and 10,000/day per IP. Our cap is 60/hour and 500/day, and every attempt counts. | `source-register.md` | Amal | Wasan |
| 9 | Source update vs polling? | The models update every few hours, so two consecutive pulls can return identical values. The API gives no per-value issue time, so our freshness is based on retrieval time (Fresh ≤ 1.5 h, Delayed ≤ 3 h, then Stale). | Dashboard | Amal | Alaa |
| 10 | Why 48 hours and 576? | 4 × 48 = 192 city-hour pairs, each with 3 variables, so 576 cells. We say 576 values, not 576 hours. | Step 4 | Amal | Shaden |
| 11 | Why one reference hour per cycle? | The same `start_hour`/`end_hour` for all four cities (reference to +47 h) with `timezone=GMT` and `unixtime`, so the comparison covers exactly the same hours. | Step 3 (`request.json`) | Amal | Wasan |
| 12 | What happens on a 429? | We honour `Retry-After`. If the wait is longer than the cycle allows, the run is recorded as `deferred` with `next_allowed_at` in `http-budget.json`, which survives a restart. T08: 9 tests passed. In the demo a deferred run means "no new publication" (exit 3, F2). | T08 | Amal | Alaa |
| 13 | Timeout or 503? And 400? | Timeouts and 502/503/504: up to 3 attempts (5 s connect, 20 s read). 400/401/403: stop, no blind retries. T07: the timeout stopped at 3 attempts and the previous publication stayed intact. | T07/T08 | Amal | Shaden |
| 14 | What if two collectors run at once? | A session advisory lock is taken before any HTTP request. The second returns `collector_busy` with zero requests (T16). | T16 | Amal | Wasan |
| 15 | How is raw data stored? | Every attempt in `raw/source=forecast/city=<id>/date=…/run_id=…/attempt=…/` (request.json, response.bin, response-meta.json) with SHA-256, before parsing, never overwritten. | Step 3 | Amal | Alaa |

## 3. Storage, transformation and SQL (R2, P3)

| # | Question | Short answer | Where we show it | Owner | Asked first |
| --- | --- | --- | --- | --- | --- |
| 16 | Explain the ER diagram. | 4 tables and 6 FKs: values → cities, values → variables, three from values → runs (first seen, last seen, last changed), and `cities.geo_run_id` → the bootstrap run (migration 002). | Slide 5 | Shaden | Wasan |
| 17 | What is the business key? | `(city_id, variable_id, valid_at)`, enforced as the primary key. | `001_schema.sql` | Shaden | Amal |
| 18 | Why PostgreSQL and not DuckDB? | We need FKs, transactions, atomic publication, REPEATABLE READ reads, separate roles and window functions, with a writer and a reader at the same time. | Slide 5 | Shaden | Alaa |
| 19 | Which constraints live in the database? | `chk_valid_at_hour`, `chk_value_finite`, `chk_humidity_range`, `cities_geo_provenance_complete`. In T17 it rejected an unknown city, a non-hour timestamp, 150, Infinity, NaN and an INSERT by the reader. | T17 | Shaden | Wasan |
| 20 | What happens when a value doesn't change? | `last_seen` advances and `last_changed` stays, compared with `IS DISTINCT FROM`. The UPDATE count is not the number of forecasts that changed. | T03/T04, step 5 | Shaden | Amal |
| 21 | How do you keep history in a latest-state table? | The table keeps the newest value per key; older versions are rebuilt from `raw/` and `manifests/`. That is why the database and the archive are backed up together (T11). | Slide 5 | Shaden | Alaa |
| 22 | What if the same acquisition is replayed? | A no-op: the guard `EXCLUDED.retrieved_at > last_seen_at` blocks the write. T02: zero writes, same hash. An older acquisition is rejected (T13). | T02/T13 | Shaden | Wasan |
| 23 | What if the write fails half-way? | The four cities, the manifest and the status are one transaction, so everything rolls back. If exporting the manifest file fails after the commit, the publication stays and `artifact_export_warning` is recorded (T09). | T09 | Shaden | Amal |
| 24 | ROWS vs RANGE, and why count = 3? | ROWS counts rows; RANGE is a time span. The 3-hour moving average appears only when the window is complete, so a gap never looks complete. | `003_views.sql` | Shaden | Alaa |
| 25 | Why DENSE_RANK? | Ties share a rank, and a rank is shown only when all four cities have the value. | T12 | Shaden | Wasan |
| 26 | Why can't the reader write? | The dashboard needs SELECT only; an INSERT by the reader is refused (T17, and E-D05 T18 on `swm` and `swm_test`). | T17 | Shaden | Amal |

## 4. Data quality and provenance (R3, P3)

| # | Question | Short answer | Where we show it | Owner | Asked first |
| --- | --- | --- | --- | --- | --- |
| 27 | What real problems did the source have? | **DQ-01:** "Riyadh" returned the city (PPLC) and three airport/airbase records (AIRB/AIRP/AIRH); we accept only the expected ID, SA and PPL*. **DQ-02:** Makkah requested at 21.42664, 39.82563 returned grid cell 21.405973, 39.857143 (≈ 3.99 km); we keep both. **DQ-03:** a request in Asia/Riyadh returned local times with `utc_offset_seconds = 10800`; mixing them shifts the window by 3 hours, so we request GMT and store UTC. Approved by Amal and Shaden on 24 Nov. | `quality-cases/` | Wasan | Amal |
| 28 | Is 150 % a real source problem? | No. It is a synthetic fixture in `swm_test` for testing quarantine, kept apart from DQ-01/02/03. | Step 6 | Wasan | Shaden |
| 29 | Quarantining a cell vs failing a cycle? | Two layers. Envelope (arrays, 48 values, units, consecutive hours): any error fails the whole cycle with nothing published. Cell (bool, numeric string, null, non-finite, wrong unit, humidity outside 0–100): that cell alone is quarantined with a fixed error code. | T06/T07 | Wasan | Alaa |
| 30 | Do you fill a quarantined cell with an older value? | No. In T06, run 3 has 575 cells; the older value for that key stays in the table but its `last_seen` is older, so it is not part of the publication. Humidity 191/192, temperature 24/24. | Step 6 | Wasan | Shaden |
| 31 | Why Pydantic and SQL constraints? | Pydantic validates nested JSON before it becomes a table and defines the collector–database interface; constraints stop leaks even if the code changes. We chose it over Pandera because validation happens before tabulation. The cost: rules live in two places. | Report 6.1 | Wasan | Amal |
| 32 | Why reject booleans and numeric strings? | In Python `True` is an int, so it must be rejected explicitly. A numeric string is not a number from the source. | `schemas.py` | Wasan | Alaa |
| 33 | How do you know tests never touch production? | `swm_test` is a separate database, `is_test = true`, files under `artifacts/test/`, and `demo-invalid` refuses anything but `RUN_MODE=test` + `swm_test`. Production traces never read test files (T18). | T18 | Wasan | Shaden |
| 34 | How many tests do you have? | 18 scenarios defined before implementation, with 7 fixtures. At I01: 240 tests and 15 subtests passed, with 47 database tests skipped because they need opt-in; those ran in C05, C06 and I02 against isolated PostgreSQL 17. | Backup slide | Wasan | Alaa |

## 5. Serving and lineage (R4, P2, P4)

| # | Question | Short answer | Where we show it | Owner | Asked first |
| --- | --- | --- | --- | --- | --- |
| 35 | Trace this number to its source. | Key → `last_seen_run_id` → manifest → `raw_path` + SHA-256 → JSON pointer → view → chart. A moving average shows its formula, window and every contributing cell, each with its own trace. Lineage covers 51 core columns and 76 view columns. | Step 4, Quality & Trace | Shaden + Alaa | Wasan |
| 36 | How do you avoid mixing two runs on one page? | We pick the run and read its values and indicators in one READ ONLY REPEATABLE READ transaction. T10: the reader stayed on A after B committed; the next read saw all of B. | T10 | Alaa | Amal |
| 37 | Why not show "0 hours" when data is missing? | Fewer than 24 readings means the count and rank are withheld (NULL) and the maximum is labelled partial. In D04 (Makkah 23/24, synthetic) the dashboard and the independent SQL both withheld the count, with zero mismatches. | E-D04 | Alaa | Shaden |
| 38 | Is the threshold an official warning? | No. It is a 40 °C educational indicator stored in each run's `config_snapshot`, not an official warning or health limit. | Slide 10 | Alaa | Wasan |
| 39 | Does the dashboard call the API? | No. It reads PostgreSQL every 20 s. In D03 it made zero requests before, during and after a publication. | E-D03 | Alaa | Amal |
| 40 | Does missing humidity invalidate the heat result? | No, coverage is per variable (T06: humidity 191/192, temperature 24/24). | Step 6 | Alaa | Shaden |
| 41 | Can the trace read a file outside the archive? | No: absolute paths, `..` and symlinks are rejected, and production never reads `artifacts/test` (T18, 18/18 in E-D05). | T18 | Alaa | Wasan |

## 6. Recovery and operations (R1, P2)

| # | Question | Short answer | Where we show it | Owner | Asked first |
| --- | --- | --- | --- | --- | --- |
| 42 | What if the laptop shuts down? | The database is on a named volume and the archive on a bind mount. On restart the loop takes the lock first, marks any interrupted run `abandoned`, and checks only the current hour: no burst of requests. | Report 5 | Amal | Alaa |
| 43 | Did you test restore? | Yes (T11/I03): restart, backup, then restore into a separate database with `--network none`: 576 rows, run 3 (575 + 1) and 42 matching hashes. Alaa rebuilt it on macOS in 166 s. | E-I03 | Amal | Shaden |
| 44 | What if the internet drops now? | The cycle is `failed` with nothing partial published; the dashboard shows the last successful publication with its time, and the badge moves to Delayed then Stale. In the demo, step 2 exits 3 and step 3 continues on that publication. | F1 | Amal | Wasan |

## 7. Team and planning (R5, P5)

| # | Question | Short answer | Where we show it | Owner | Asked first |
| --- | --- | --- | --- | --- | --- |
| 45 | How did you set and verify goals? | G1–G9 in the charter, each with a measurable criterion and a test. G1–G6 are met within their tested scenarios. D07 verified G7 in the integrated dashboard. I04 audited all 12 rubric criteria for G8 and recorded its findings. I06 records the final rehearsal Q&A for G9. | Slide 8 | All | Wasan |
| 46 | Which problems actually happened, and how did you fix them? | (1) Views missing after start-up in I01: `003_views.sql` is now applied after the cities and before the dashboard. (2) Start-up stalled at the PostgreSQL version check: `sudo -v` first and stdin from `/dev/null`. (3) The first I03 peer rebuild failed on `/app/src` permissions: Dockerfile fixed, macOS rebuild passed before `f04bdc3` was approved. (4) Branch histories diverged at B05: merged from a cleaned base, keeping authors. | `I01-integration-issues.md`, RV-I03 | All | Shaden |
| 47 | Which risks did you expect, and how were they mitigated? | R01–R06: Docker, throttling, missing values, one city failing, DB/dashboard mismatch, source format change. Each has a tested mitigation (F02, T08, T06, T07/T09, D04, C02/T07). | Slide 9 | All | Amal |
| 48 | How did you share leadership? | Four phases; each area was led by a different member in each phase (report Table 16). Actual leadership is recorded per task: F01 Alaa, F02/F04/I03 Amal, F03 Shaden, I02/C07 Wasan, I01 Alaa. | `leadership-log.csv` | All | Alaa |
| 49 | How do we know everyone wrote code? | 38 completed tasks, each with one owner or coordinator and a different reviewer. Work was exchanged as Git bundles merged with `--no-ff` to keep authors. 103 commits (Alaa 37, Shaden 28, Amal 21, Wasan 17); counts are not a measure of effort. Each member did a walkthrough of a part she doesn't own (1 Dec). | `contribution-matrix.csv`, `review-log.md` | All | Wasan |

## 8. Hard questions to expect

| # | Question | Short answer | Owner | Asked first |
| --- | --- | --- | --- | --- |
| 50 | Is this really multi-source? | Two different datasets (Forecast and Geocoding/GeoNames) from one access provider, with a real join and the FK `geo_run_id`. We don't claim independent providers; the instructor decides. | Amal | Alaa |
| 51 | Why hourly and not every 15 minutes? | The data is hourly and the models update every few hours; 15 minutes would quadruple requests with no new information. | Amal | Shaden |
| 52 | Why no WebSocket? | The source is a periodic API, not a bulk feed, so the streaming condition doesn't apply. | Amal | Wasan |
| 53 | Does SHA-256 prove the forecast is correct? | No. It proves the bytes are unchanged since we recorded them, not that the provider is accurate. | Shaden | Alaa |
| 54 | What is missing? | Model metadata to measure issue-time freshness, automated archive retention and backup, and an evidence index updated by the collector itself. | Alaa | Amal |
| 55 | What in the evidence is synthetic? | Dashboard and failure tests ran on `swm_test` or isolated instances with synthetic data, labelled as such. Live collection is shown in I01 run 2 and in step 2 of the demo. | Wasan | Shaden |

Rehearsal results (who answered which question, the outcome and the fix) are recorded in `evidence/E-D07/E-D07.md`, not in this file.
