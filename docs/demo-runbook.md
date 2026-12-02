# Presentation and Live Demo Runbook — Saudi Weather Monitor

| | |
| --- | --- |
| Task | D07 — Prepare the presentation and live demonstration |
| Executor / reviewer | Alaa Marshad (D) / Amal Mustafa (A) |
| Criteria covered | P1–P6 |
| Evidence | E-D07 (`evidence/E-D07/E-D07.md`) |
| Release | `i05-release-candidate`. See the release manifest for the commit. |
| Verification | D07 verified the scripts against the I03 base on macOS and WSL. I06 records the two timed team rehearsals on the I05 release. |

`scripts/demo.sh` is built on the release as it is: the container names from `scripts/start-local.sh`, the tables from `sql/001_schema.sql` and `sql/migrations/002_city_provenance.sql`, the views from `sql/003_views.sql`, and the CLI commands that exist (`bootstrap-cities`, `collect-once`, `collect-loop`, `status`, `demo-invalid`). Anything in `[ ]` is filled from a real rehearsal only.

## 0. Rules during the presentation

1. Step 2 is the **only live collection cycle in the demonstration**. A successful cycle makes four forecast requests. Anything from `swm_test` is called a "synthetic test fixture", out loud.
2. `demo-invalid` runs only with `RUN_MODE=test` and `DB_NAME=swm_test`. The CLI refuses anything else (E-D05, T18).
3. No `docker rm`, `volume rm`, `prune` or image rebuild during the talk. The script does none of these.
4. We never exceed the budget (60 attempts per hour, 500 per day) or ignore `Retry-After` for the demo.
5. Screenshots are a declared fallback only, never presented as live.
6. Each speaker has 3–4 points in the slide notes. Nobody reads long text.
7. One command per step. Every step reads its state from the database, so a failed step can be re-run on its own.

## 1. Presentation, live demonstration and questions

The Blackboard instructions allocate 10 minutes to the slides and 5 minutes to the live demonstration. Questions follow the demonstration.

| Time | Content | Speaker | Slide or screen |
| --- | --- | --- | --- |
| 0:00–1:00 | Project question, scope and goals | Alaa | 1–2 |
| 1:00–3:00 | Sources, request budget and the four stages | Amal | 3–4 |
| 3:00–5:00 | ER relationships, transactional upsert and SQL views | Shaden | 5–6 |
| 5:00–7:00 | Source quality, provenance and validation | Wasan | 7 |
| 7:00–8:30 | Goal evidence, work distribution and blockers | All four | 8–9 |
| 8:30–10:00 | Trade-offs, limitations and handoff to the demo | Alaa | 10–11 |
| 10:00–11:15 | Live collection, publication counts and one raw artifact hash | Amal | Steps 1–3 |
| 11:15–12:15 | Trace one value and show the history and duplicate-key checks | Shaden | Steps 4–5 |
| 12:15–13:05 | Show the declared synthetic RH 150 test and its quarantine record | Wasan | Step 6 |
| 13:05–14:45 | Change both filters and match one heat-alert value to SQL for the same run | Alaa | Step 7 |
| 14:45–15:00 | Resume the hourly collector and show its status | Amal | Step 9 |
| After 15:00 | Questions about any part of the project | All four | Q&A and backup slides |

## 2. Preparation

### Day before (T-24 h)
- [ ] Check that `git rev-parse HEAD` matches the I05 release manifest. Build the application image from that checkout.
- [ ] Record two full timed rehearsals on the I05 release in E-I06. Use the **separate working copy** in section 5.
- [ ] `invalid-twice` passed on the rehearsal `swm_test`, and step 9 brought the loop back up (section 5).
- [ ] Backup screenshots ready: E-D03 (filters), E-D04 (heat), E-D05 (T06 and trace), I03 (restart and restore).
- [ ] `docs/q-and-a.md` reviewed in rehearsal 1.

### T-60 min, on Amal's laptop (production checkout)
- [ ] On mains power, sleep disabled, notifications muted.
- [ ] Rehearsal instance stopped (`sudo -E bash scripts/stop-local.sh` in the rehearsal copy) so it does not collect in parallel.
- [ ] ```bash
      cd ~/saudi-weather-monitor
      sudo -v
      sudo bash scripts/stop-local.sh                   # required if anything in the checkout changed (e.g. demo.sh): start-local rebuilds the image and refuses to swap it under a running dashboard
      sudo bash scripts/start-local.sh --collect-once   # creates/refreshes swm-collector and the dashboard
      sudo bash scripts/start-local.sh --collect-loop   # starts the hourly loop swm-collector-loop
      ```
- [ ] Screen: terminal at 18 pt or larger, browser on `http://127.0.0.1:8501`, slides.

### T-15 min
```bash
export RELEASE_COMMIT=[SHA]
sudo -E bash scripts/demo.sh preflight     # required: 0 failure(s)
```
- [ ] No run with status `running`. If there is one, wait for it to finish.
- [ ] Latest publication younger than 1.5 h; dashboard badge shows **Fresh**.
- [ ] Dashboard on the Forecast tab with default filters.
- [ ] No `.env` file or password visible on screen.

## 3. Live steps

Every command is `sudo bash scripts/demo.sh <n>`. Logs go to `evidence/demo/<utc>_<step>.log`.

**Exit codes.** `0` means the step showed what was planned. `3` (step 2 only) means **no new publication**: the run was deferred, skipped as `collector_busy`, failed, or a cycle was still running after 30 s. The CLI exits 0 for deferred and skipped runs too, so the script decides from the database, not from the exit code. `1` means an error: use the step's fallback. Step 7 returns `1` when the dashboard does not open, even if its SQL table printed: the table is the F5 fallback, not a pass.

| Step | Who | What to say (one sentence) | What must appear | Time | On failure |
| --- | --- | --- | --- | --- | --- |
| 1 | Amal | "Three containers on one network; the database lives on a named volume." | `swm-db`, `swm-collector-loop`, `swm-dashboard` Up; `swm-collector` Exited (one-shot); `status` prints the last attempt and publication | 15 s | F4 |
| 2 | Amal | "We pause the loop so it can't compete for the lock, and run one real collection." | `OK new publication: run N`, 576 accepted, `http_requests = 4`. `chg = 0` is normal | 30 s | Exit 3 → F1/F2 |
| 3 | Amal | "This is the request as sent; files are partitioned by source/city/date/run/attempt; the hash in the database matches the bytes." | Uses the **last successful publication**. If the latest attempt failed or was deferred, it says so first. `request.json`, 4 `response.bin`, manifest SHA-256, 4 `OK` hash lines | 30 s | F7 |
| 4 | Shaden | "One value from the latest publication, back to the raw file and its JSON pointer." | 576 cells, 192 city-hours, then `sha256 matches` and `raw value == DB value`; then the same chain in **Quality & Trace** | 40 s | F7 |
| 5 | Shaden | "The table holds the latest state: no duplicates; new keys come from the window moving forward." | `duplicate_keys = 0`, `live_in_run = 576`, `new_keys_in_run`, `older_hours_kept` | 20 s | — |
| 6 | Wasan | "This is a declared synthetic fixture in swm_test: humidity 150 % for Makkah at hour 7." | baseline 576/0, then `published_with_quarantine` 575/1, a `humidity_out_of_range` record with its pointer, `575\|0` check, production unchanged | 50 s | F6 |
| 7 | Alaa | "The dashboard reads PostgreSQL as a read-only user inside one snapshot and never calls the API." | `OK dashboard opens`; the step **fails** if the dashboard does not open, even when the SQL table prints. Two charts, two filters, **Heat Alert — Next 24 Hours** (40 °C, hours/24, first exceedance, max, rank), coverage, **Fresh**; the same numbers in `v_city_summary` for the same run | 100 s | F5 |
| 8 | All four | "These are the measured goals and their status today." | Slide 8 during the presentation | Included in 7:00–8:30 | — |
| 9 | Amal | (silent, right after step 7) | `swm-collector-loop` started **and still running 8 s later**; last log lines shown | 15 s | `sudo docker logs --tail 15 swm-collector-loop`, then `sudo bash scripts/start-local.sh --collect-loop` |

**In the dashboard (step 7), in order:**
1. Freshness badge: Fresh up to 1.5 h, Delayed up to 3 h, then Stale. Based on retrieval time, not model issue time.
2. **Forecast Filters**: set **Cities** to two cities, then the period to 24 h and 48 h. Both charts update.
3. **Heat Alert**: read the city with the most hours above the threshold and its first exceedance in Saudi time. The 40 °C threshold comes from the run's `config_snapshot`.
4. **Publication coverage**: if incomplete, it reads "partial" and the count is withheld, never shown as zero.
5. Pick one number and match it in the `v_city_summary` table in the terminal.

**In Quality & Trace (step 4):** "Latest Publication" → "Fetch Attempts" → "Trace a Displayed Value to Source Data and SQL". Choose Makkah / temperature_2m / the hour shown in the terminal and point out the grid distance (DQ-02).

### 3.6 Fixtures and account used in step 6
The application image leaves out `tests/` and `docs/evidence/` (`.dockerignore`), but `demo-invalid` reads `tests/fixtures/generated/*.json` and `docs/evidence/a03-bootstrap.json`. Step 6 therefore mounts both folders **read-only** from the checkout into the container. Found in technical check 1 on 2 Dec 2026.

`demo-invalid` bootstraps the cities inside `swm_test` and may apply `sql/migrations/002_city_provenance.sql`. In `start-local.sh`, `swm_writer` has only SELECT on `cities`. Step 6 therefore uses the admin account from `.env.db`, **inside `swm_test` only**, as E-D05 did. Production is written only by `swm-collector` with the writer account. If `sql/005_database_roles.sql` has been applied to `swm_test`, set `SWM_TEST_DB_USER=swm_writer`.

## 4. Declared failure plan

The script waits **at most 30 s** for a running cycle (`SWM_WAIT_SECONDS`, default 30), the same limit as F2.

| Code | Symptom | What we say | What we do | What we don't do |
| --- | --- | --- | --- | --- |
| F1 | No internet or connection failure (step 2 exit 3, status `failed`) | "The cycle failed and nothing partial was published. This is the last successful publication and its time." | The script has already printed the last successful publication. Continue with step 3, which uses it | Present old data as a live fetch |
| F2 | Slow source, 429, `collector_busy`, or a cycle still running (exit 3, status `deferred`, `skipped` or "still running after 30 s") | "The lock, the budget and Retry-After are working: the cycle was deferred or skipped with zero requests." | No retry. Continue with step 3 on the last successful publication | Re-run step 2 again and again |
| F3 | Values unchanged (`chg = 0`) | "last_seen advanced and last_changed stayed (T04). The model updates every few hours." | Point at `same = 576` | Edit raw files to make values change |
| F4 | Docker not working | "The live demo did not complete. These screenshots show a recorded verification run." | `docker version`, then guide section 31 for at most 60 s, then the backup slides | Reinstall anything or delete a volume |
| F5 | Dashboard does not open | "We check the container and show the same numbers from SQL." | `sudo docker logs --tail 30 swm-dashboard`, then `sudo docker restart swm-dashboard` once; rely on the step 7 table | Edit code |
| F6 | `demo-invalid` fails or the result is not 576/0 then 575/1 | "This test runs in a separate database; production is unaffected." | Show E-D05/t06 (run 3: 575/1) and say it is saved evidence | Ever run the injection against `swm` |
| F7 | A hash or value does not match | "This is a mismatch we record, not hide." | Keep the log; after the talk it goes into `risks.csv` as an observed issue | Carry on as if it passed |

**Running behind in the demonstration:** summarize step 5 with `duplicate_keys = 0`. Leave detailed goal discussion and diagnostic logs for Q&A.

## 5. Isolated rehearsal on the real application

`artifacts/` belongs to the checkout. Two instances started from the same checkout would share raw files, manifests, quarantine records and the HTTP budget file, even with different container names and ports. Rehearsals therefore run from a **separate working copy**. `demo.sh preflight` fails, and `all` and `invalid-twice` refuse to start, when another instance mounts the same `artifacts/`.

**One command.** `scripts/rehearsal.sh` does all of this section, from the production checkout:

```bash
sudo bash scripts/rehearsal.sh          # separate copy, separate instance, preflight, invalid-twice, all, loop check
sudo bash scripts/rehearsal.sh stop     # after the team rehearsals
```

It runs `demo.sh isolation` **before any container starts** and stops with nothing started if another instance mounts the copy's `artifacts/` or the instance name is `swm`. Then it starts the instance, runs the checks, prints PASS/FAIL per check and copies the logs to `evidence/E-D07/`.

**On macOS** (Docker Desktop, no sudo), use a separate clone of the release instead of a worktree. `--here` creates `.env` files with new random passwords for this test instance:

```bash
cd ~/Downloads                      # where I03-approved.zip and D07.zip were unzipped
git clone --branch i03-recovery I03/I03-release.bundle ~/swm-rehearsal
cp D07/scripts/*.sh ~/swm-rehearsal/scripts/
cd ~/swm-rehearsal
bash scripts/rehearsal.sh --here
bash scripts/rehearsal.sh stop --here   # afterwards
```

The manual equivalent on Ubuntu/WSL:

```bash
# 1. Separate working copy at the release commit (shares .git only)
cd ~/saudi-weather-monitor
git worktree add --detach ../swm-rehearsal [RELEASE_COMMIT]
install -m 600 .env.db .env.collector .env.dashboard ../swm-rehearsal/
cp scripts/demo.sh ../swm-rehearsal/scripts/      # only until demo.sh is committed

# 2. Separate instance: own containers, volume, swm/swm_test databases, port and artifacts/
cd ../swm-rehearsal
export SWM_INSTANCE=swm-rehearsal SWM_DASHBOARD_PORT=8502
sudo -E bash scripts/demo.sh isolation            # BEFORE starting anything: no other instance mounts this artifacts/
sudo -E bash scripts/start-local.sh --collect-once
sudo -E bash scripts/start-local.sh --collect-loop
sudo -E bash scripts/demo.sh preflight            # must show: artifacts/ used only by swm-rehearsal

# 3. Real-application checks required before the presentation
sudo -E bash scripts/demo.sh invalid-twice        # step 6 twice on the same swm_test
PAUSE=1 sudo -E bash scripts/demo.sh all          # full rehearsal; ends with step 9 and a timing table
sudo docker ps --filter name=swm-rehearsal-collector-loop   # loop still Up after the run

# 4. Afterwards
sudo -E bash scripts/stop-local.sh                # stops; keeps volume and archive
```

A rehearsal makes one real collection (4 requests), so two rehearsals are about 8 requests, far below the internal cap. `all` writes `evidence/demo/<utc>_all.log` and `<utc>_all_summary.tsv` (step, result, seconds). Both go into E-D07.

**A rehearsal passes only if:** preflight shows 0 failures; `invalid-twice` prints `demo-invalid passed twice`; step 2 ends in `new publication`, or exit 3 is handled exactly as F1/F2 say; step 9 shows the loop still running; and the full talk takes 15:00 or less under the instructor's format.

## 6. After the presentation
- [ ] `sudo bash scripts/demo.sh 9` if it was not run.
- [ ] Add the day's `evidence/demo/*.log` to `evidence/manifest.csv` with SHA-256 (E-D07).
- [ ] Record any real failure in `risks.csv` as an `Observed issue`.

## 7. Command reference

```bash
sudo bash scripts/demo.sh preflight   # no API requests, no writes
sudo -E bash scripts/demo.sh isolation      # rehearsal copy, before start-local
sudo bash scripts/demo.sh 1 ... 7     # one step
sudo bash scripts/demo.sh 9           # restart the loop and check it stays up
sudo -E bash scripts/demo.sh all            # rehearsal copy only
sudo -E bash scripts/demo.sh invalid-twice  # rehearsal copy only

# Optional
sudo TRACE_CITY_ID=108410 bash scripts/demo.sh 4     # Riyadh instead of Makkah
sudo SWM_TEST_DB_USER=swm_writer bash scripts/demo.sh 6
```
