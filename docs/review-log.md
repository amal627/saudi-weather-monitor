# Saudi Weather Monitor — Review Log

This log records repository checks and reviews of changes submitted for integration. Review records identify the task, the revision reviewed, the reviewer, the findings, and the decision. Verified fixes and test results are recorded with the review.

This is the completed review log supplied in the team handoff. Original package locators are written as code, not as links into this repository. Some historical records use Wasan Majed; the current team name is Wasan Alharbi. Recorded revisions refer to the original history; see the [commit ID map](history/commit-id-map.csv). The latest automated verification is [separate](verification-2026-12-03/README.md).

## F04 — Baseline repository review

| Review item | Current record |
| --- | --- |
| Repository lead | Amal Mustafa |
| Reviewer | Alaa Marshad |
| Primary repository | Initialized on the `main` branch in Ubuntu on WSL 2 |
| Collaboration workflow | Documented in [README.md](team-git-workflow.md) |
| Baseline commit | `0a2b5c3853a119ed078e9f2d94f7f88eea96fc9c` on `main`. [Git log](team-records/evidence/baseline-git-log.txt) |
| Bundle verification | Passed. The baseline bundle (original package: `../saudi-weather-monitor-baseline.bundle`) contains the expected revision and its complete history. [Verification record](team-records/evidence/baseline-bundle-verification.txt) |
| Independent restoration | Passed on Wasan Majed’s Windows 11 computer. The restored commit ID matched the baseline, and the working copy was clean. [Restoration record](team-records/evidence/baseline-restore-check.txt) |
| Review decision | Alaa Marshad reviewed the F04 evidence and approved the task. |

## D01 — Dashboard design review

| Review item | Record |
| --- | --- |
| Design lead | Alaa Marshad |
| Reviewer | Shaden Abdlgader |
| Reviewed materials | Updated `dashboard-spec.md`, `dashboard-wireframe.md`, and `field-matrix.md`, based on the approved F03 version 1.0 contract. |
| Verified updates | The city cards label the forecast reference hour in Saudi Arabia time. The quality screen shows the displayed publication separately from the latest collection attempt and retains the last published data and original retrieval time after a failed or deferred attempt. |
| Review decision | Shaden Abdlgader approved the updated D01 design. |

## B01 — Database design review

| Review item | Record |
| --- | --- |
| Design lead | Shaden Abdlgader |
| Reviewer | Amal Mustafa |
| Reviewed revision | `6b93bc01ddde6fa8078996531a4473ed7769aeac` on `member-b-storage`, authored by Shaden Abdlgader. The submitted files matched the contents of the reviewed Git revision. |
| Reviewed materials | `sql/001_schema.sql`, `docs/er.svg`, and `docs/storage-decisions.md`. |
| Findings and corrections | The ER diagram shows four tables and five one-to-many relationships, including all three run-tracking links. The SQL defines checks for hourly timestamps, finite values, and humidity within 0–100%, and includes the `manifest` JSONB field. The storage rationale documents atomic publication and archival storage. |
| PostgreSQL evidence | `docs/evidence/B01-foreign-keys.png` shows the five foreign keys. `docs/evidence/B01-manifest-columns.png` shows the `manifest` and `manifest_path` columns. The `CHECK` definitions were reviewed in the SQL file. |
| Follow-up review | One cardinality label was repositioned in `docs/er.svg` for readability. A comparison with the previously approved revision `123ab94b221d42cc38d23a392292da79ec85ee03` confirmed that the diagram was the only file changed. |
| Review decision | Amal Mustafa approved the updated B01 design. |

## C01 — Data quality plan and fixture review

| Review item | Record |
| --- | --- |
| Task lead | Wasan Majed |
| Reviewer | Alaa Marshad |
| Reviewed package | Final `C01.zip`, including `docs/test-plan.md`, the two fixture manifests, and seven generated JSON fixtures. |
| Git revision | `a1acf2c08bf736345703fdce4d106862cc459109` on `feature/C01-quality-fixtures`. Bundle `SaudiWeather-C01-a1acf2c.bundle`. |
| Git author | Wasan Alharbi, listed as Wasan Majed in the team records (وسن ماجد الحربي). |
| Bundle verification | The branch includes the agreed F04 baseline. All ten files match the approved package after normalizing line endings. |
| Verified findings | The baseline contains 192 city-hour pairs and 576 readings. The six variants isolate the intended changes. The plan documents expected results for T01–T18, including deferral and persistence of `next_allowed_at` in T08 when `Retry-After` exceeds the cycle allowance. |
| Review decision | Alaa Marshad approved the final C01 test plan, manifests, and fixtures. |

## A02 — HTTP client and raw archive review

| Review item | Record |
| --- | --- |
| Task lead | Amal Mustafa |
| Reviewer | Wasan Majed |
| Reviewed revision | `0f5400a5de8ba9309579ed56e150370a3f4055a2` on `member-a-http-client`. Bundle `member-a-http-client.bundle`. |
| Reviewed files | `src/weather_project/clients.py`, `src/weather_project/archive.py`, `src/weather_project/settings.py`, `tests/test_clients.py`, `config/variables.json`, and the A02 test evidence. |
| Unit test verification | All seven A02 tests passed from the project repository in Ubuntu on WSL at the reviewed commit. The run completed in 0.027 seconds and reported `OK`. |
| Deflate archive verification | A local HTTP server returned `Content-Encoding: deflate`. The archived bytes matched the decoded `response.content` byte for byte. The SHA-256 and the archived content encoding and body representation metadata matched the expected values. |
| E-A02 evidence | `docs/evidence/a02-tests.txt`, `docs/evidence/a02-mock-attempts.json`, and `docs/evidence/a02-live-sample.json` in the A02 handoff. The terminal capture records both final review checks. |
| Review decision | Wasan Majed approved A02 after both requested checks passed. |

## B02 — Database initialization and permissions review

| Review item | Record |
| --- | --- |
| Task lead | Shaden Abdlgader |
| Reviewer | Wasan Majed |
| Reviewed revision | `d36b796a2e76cba881a709cde28220514da1fa4a` on `member-b-storage`. Bundle `member-b-storage-final.bundle`, included in `B02.zip`. |
| Initialization | The isolated clean-start log shows that `init-db.ps1` created `swm` and `swm_test`, verified schema version 1, and configured runtime privileges. The rerun log shows that both databases were preserved and the three seed rows in `swm_test` were still present. |
| T17 constraints | The captured PostgreSQL output shows duplicate key rejection (`23505`), foreign key rejection (`23503`), and check constraint rejections (`23514`) for 150% humidity, NaN, Infinity, and a non-hourly timestamp. The constraint and duplicate key tests record successful rollbacks. |
| Reader permissions | The `swm_reader` login selected three rows in `swm_test`. Effective privileges allow SELECT and deny INSERT, UPDATE, and DELETE. The actual INSERT attempt was denied (`42501`). The final role record identifies `swm_reader` as the dashboard account. |
| Git verification | The submitted files match their counterparts in the bundle after normalizing text formatting. The branch includes the approved B01 revision. The database configuration template and full T17 SQL script are included in the bundled repository. |
| Review decision | Wasan Majed approved the final B02 package. |

## A03 - City bootstrap and geocoding review (RV-A03)

| Review item | Record |
| --- | --- |
| Task lead | Amal Mustafa |
| Reviewer | Shaden Abdlgader |
| Initial review | Requested repeatable A03 tests, the original geocoding archive files in the handoff, and updated test evidence and review documentation. |
| Fixes verified | Added seven A03 tests covering city selection, airport and identity rejection, zero or multiple matches, and cache reuse. All 14 A03 and A02 tests passed. |
| E-A03 evidence | `docs/evidence/a03-tests.txt` records the test run. `docs/evidence/a03-bootstrap.json` records the live run, with four requests on the first bootstrap and zero on the second. The handoff includes the 12 original archive files and the bootstrap manifest. All four response SHA-256 hashes matched. |
| Revision for re-review | `6f3c2840b6a1f73ded6599f18874d77abb4645b4` on `member-a-city-bootstrap`. Verified bundle `member-a-city-bootstrap.bundle`. |
| Review decision | Shaden Abdlgader approved the updated A03 handoff at commit `6f3c284`. |

## A01 - Weather sources and licensing review (RV-A01)

| Review item | Record |
| --- | --- |
| Task lead | Amal Mustafa |
| Reviewer | Wasan Majed |
| Evidence | A01 `docs/source-register.md` and `docs/licenses.md`. |
| Review decision | Wasan Majed reviewed and approved the source register and licensing documentation. |

## C02 - Forecast envelope validation review (RV-C02)

| Review item | Record |
| --- | --- |
| Task lead | Wasan Majed Alharbi (Git author: Wasan Alharbi). |
| Reviewer | Amal Mustafa |
| Initial review | Requested acceptance of valid envelopes with no returned grid coordinates, retention of the archive path, and corrections to the schema and negative evidence. |
| Fixes verified | The validator uses archived request coordinates to verify the city, accepts missing returned grid coordinates, validates returned coordinates when present, and retains the archive path and SHA-256. The real A02 Makkah response remains valid with distinct requested and returned coordinates. |
| E-C02 evidence | The submitted log records 17 passing tests, including invalid arrays, units, and timestamps. The package includes positive and negative evidence with field paths and the ForecastEnvelope JSON Schema. |
| Git verification | C02.zip contains member-c02-schemas.zip and member-c02-schemas.bundle. All 38 files match the bundle tree after normalizing text line endings and UTF-8 BOM. The branch includes the approved A02 and C01 commits. |
| Reviewed revision | e24f0f562470d420bc706bf6e4bb8495b71e3d14 on feature/C02-schemas. |
| Review decision | Amal Mustafa approved the final C02 deliverables. |

## C03 - Cell validation and quarantine review (RV-C03)

| Review item | Record |
| --- | --- |
| Task lead | Wasan Majed Alharbi |
| Reviewer | Shaden Abdlgader |
| Reviewed deliverables | Cell validation, test isolation, JSON Schema exports, and quarantine evidence. |
| Local validation | The submitted logs record 26 passing C03 tests and 50 passing repository tests. The local run accepted 575 readings and quarantined one 150% humidity reading. |
| Provenance | The quarantine record uses an archive-relative path and a JSON pointer that resolves to the rejected reading. The SHA-256 matches the archived source. |
| Reviewed revision | a6664366188ffa360cce50fa6afcfeae5eb640df on feature/C03-quality. Verified bundle member-c03-final.bundle. |
| Review decision | Shaden Abdlgader approved the C03 handoff. |

## B03 — Forecast transformation and geographic join review (RV-B03)

| Review item | Record |
| --- | --- |
| Task lead | Shaden Abdlgader |
| Reviewer | Wasan Majed |
| Reviewed revision | `18d10a3f457cb3bef8cd177f05fee3686d51d48b` on `member-b-storage`, authored by Shaden Abdlgader. The five submitted files match the copies in `member-b03-final.bundle`. |
| Reviewed implementation | `src/weather_project/transforms.py` and `tests/test_transform.py`. The transformation preserves city IDs, units, UTC timestamps, numeric precision, raw paths, SHA-256 hashes, and JSON pointers. Forecast grid coordinates are recorded separately from the verified city coordinates. |
| E-B03 evidence | `docs/evidence/E-B03-transform.json` records 576 accepted cells and 576 geographic joins for the valid fixture. The injected humidity case produced 575 accepted cells and one quarantined cell. `docs/evidence/E-B03-tests.txt` records 16 passing B03 tests within 73 passing project tests, with six passing subtests. |
| Corrections verified | `docs/evidence/RV-B03.md` documents how to install dependencies and run the B03 tests from a fresh checkout. The updated evidence identifies B04 as responsible for batch upserts and B05 as responsible for atomic publication. |
| Review decision | Wasan Majed approved the updated B03 handoff at commit `18d10a3`. |

## B04 — Upsert and recollection review (RV-B04)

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

## C04 — Source provenance case review (RV-C04)

| Review item | Record |
| --- | --- |
| Task lead | Wasan Majed Alharbi |
| Reviewer | Amal Mustafa |
| Reviewed revision | `ade75aef5821360ed621482e3f3a9cec4ae84575` on `feature/C04-delivery`. Verified bundle `member-c04-final.bundle`. |
| DQ-01 — Geocoding ambiguity | The Riyadh request and archived response match the A03 evidence. The selected city was Riyadh (108410), and three aviation candidates were rejected. The submitted A03 log records passing tests for city selection and airport rejection. |
| DQ-02 — Forecast grid coordinates | The extracted request and raw body match the A02 sample. The requested Makkah coordinates and returned grid coordinates differ by about 3.99 km. The archive records both coordinate pairs separately. |
| DQ-03 — Forecast time interpretation | The bundled historical response matches the original 486-byte file and its SHA-256. The offset and diagnostic evidence establish that 16:00 in Asia/Riyadh corresponds to 13:00 UTC. Operational requests use GMT and Unix timestamps. |
| Review decision | Amal Mustafa approved the C04 deliverables at commit `ade75ae` on 2026-11-24. |
| Gate GQ status | Completed on 2026-11-24. Amal Mustafa and Shaden Abdlgader approved the evidence, impact, and treatment documented for DQ-01, DQ-02, and DQ-03. |

## B05 — Atomic publication and run audit review (RV-B05)

| Review item | Record |
| --- | --- |
| Task lead | Shaden Abdlgader |
| Reviewer | Amal Mustafa |
| Reviewed revision | `12618a3922c12734a739233c73415c79f742b140` on `member-b-storage`. Verified bundle `member-b05-final.bundle`. The submitted evidence and review files match the bundled copies. |
| Collection and audit | Settings validation stops an invalid cycle before collection or audit creation. The integration evidence shows that a second collector is blocked before fetching and that the committed `running` audit is visible from another connection before collection. |
| T06 — Scalar quarantine | The run published 575 accepted cells and quarantined one invalid cell. The current snapshot excluded the previous reading for that key. The quarantine record retained the error code, JSON pointer, and raw response reference. |
| T07 — Collection and validation failure | The failed run recorded the verification code, field path, and archived response reference for structural failures. Queries from an independent connection confirmed that the preceding publication and its 576 rows remained unchanged. |
| T09 — Rollback and artifact export | The injected database write failure rolled back all changes and recorded a separate failed audit. The post-commit export failure left the publication intact and recorded a warning. Retrying the export restored the manifest without creating another publication. |
| E-B05 evidence | `E-B05-publication.txt` records 19 passing integration tests and 79 passing regression tests, with six passing subtests. `RV-B05.md` documents the isolated PostgreSQL setup and test commands. |
| Review decision | Amal Mustafa approved the B05 handoff at commit `12618a3` on 2026-11-24. |

## A04 — Single-cycle forecast collection review (RV-A04)

| Review item | Record |
| --- | --- |
| Task lead | Amal Mustafa |
| Reviewer | Shaden Abdlgader |
| Reviewed revision | `e572b8bb1df0838ddd393c930e7c63dfdca2dc53` on `member-a-collector-cli`. Verified bundle `member-a-collector-cli.bundle`. The live run used implementation commit `bdc68b60bf37c64ef4f09c0e70cf3f27544faf0c`. |
| Reviewed implementation | `src/weather_project/cli.py` and `src/weather_project/collector.py` provide `collect-once` and `status` and connect the existing collection, validation, and publication components. |
| Live collection | Run 2 published on 2026-11-24 at 20:21:32 UTC. Four requests produced 576 accepted readings and zero rejected readings. The handoff contains the publication manifest and the 12 original archive files. The four response SHA-256 digests match the recorded evidence. |
| T01 verification | The supplied `A04-t01-check.py` ran against an isolated `swm_test` database. The test published 576 accepted readings with zero rejections and verified 192 distinct city-hour pairs. E-A04 contains the test command, actual output, SQL counts, and test manifest. The attached script matches the recorded SHA-256. |
| Corrections verified | E-A04 includes the actual `--help` and `status` outputs. The T01 command refers to the script by its path within the delivered folder and documents the variables used to run it. |
| Review decision | Shaden Abdlgader approved the A04 handoff at commit `e572b8b` on 2026-11-25. |

## B06 — SQL analytics and coverage review (RV-B06)

| Review item | Record |
| --- | --- |
| Task lead | Shaden Abdlgader |
| Reviewer | Alaa Marshad |
| Reviewed revision | `85ba3eddc6396b2293000d596000edde4a085dcb` on `member-b-storage`. Verified bundle `member-b06-revised.bundle`. |
| Reviewed implementation | `sql/003_views.sql`, `sql/checks.sql`, and `tests/test_analytics.py`. |
| Corrections verified | The dashboard reader can select from the four analytical views. The enriched view exposes the city reference run, retrieval time, raw path, and hash. Daily summaries report the maximum available value with its coverage status. |
| T12 evidence | `E-B06-analytics.txt` records 14 passing integration tests on PostgreSQL 17.12 and eight SQL checks with zero violations. The tests cover rolling averages, gaps, ranking ties, stored thresholds, and incomplete coverage. |
| Review decision | Alaa Marshad approved the revised B06 handoff at commit `85ba3ed`. Approval recorded on 2026-11-25. |

## A05 — Application image and local containers review (RV-A05)

| Review item | Record |
| --- | --- |
| Task lead | Amal Mustafa |
| Reviewer | Alaa Marshad |
| Reviewed revision | `8237b84030056246ecee282d8784d2aeea02821b` on `member-a-local-containers`. Verified bundle `member-a-local-containers.bundle`. |
| Reviewed implementation | `Dockerfile`, `requirements.lock.txt`, `.dockerignore`, `scripts/start-local.sh`, `scripts/stop-local.sh`. |
| Collection and persistence | Published run 3 had 576 accepted readings and zero rejections. The documented restart procedure verified matching row counts, row SHA-256, raw files, and manifest before and after restarting PostgreSQL. |
| Local operation | PostgreSQL is available on loopback and retains its data in `swm-pgdata`. An isolated test verified container reuse and retention of previous logs when the application image changes. Dashboard startup is covered by the accepted D03 implementation. |
| E-A05 evidence | `E-A05-local-containers.txt` includes Docker state, mount details, image digests, database account settings, and commands to reproduce the checks. The review used the submitted execution evidence. |
| Review decision | Alaa Marshad approved the revised A05 handoff at commit `8237b84`. Approval recorded on 2026-11-25. |

## A06 — Hourly collector and interruption recovery review (RV-A06)

| Review item | Record |
| --- | --- |
| Task lead | Amal Mustafa |
| Reviewer | Wasan Majed |
| Reviewed revision | `a92809080c4685a0a506075d8c53c5a02d3ea52b` on `member-a-collector-loop`. Verified bundle `member-a-collector-loop.bundle`. |
| Reviewed implementation | The `collect-loop` command schedules forecast collection and reuses the session advisory lock and persisted HTTP request budget. Once it acquires the lock, it can mark interrupted running forecasts as abandoned. |
| T16 evidence | `E-A06-collector-loop.txt` records the isolated PostgreSQL test with synthetic forecasts. Competing manual and scheduled collectors sent zero requests during interruptions in both fetch and write. The previous publication and its rows stayed intact. The two recovery runs each published 576 test values. |
| Reproduction and regression | `docs/operations.md` documents start, status, shutdown, and T16 reproduction. Five A06 tests passed in the isolated run. The project regression run recorded 83 passing tests, 29 skipped tests, and six passing subtests. |
| Review decision | Wasan Majed approved the A06 handoff at commit `a928090`. Approval recorded on 2026-11-25. |

## A07 — Local operations and recovery review (RV-A07)

| Review item | Record |
| --- | --- |
| Task lead | Amal Mustafa |
| Reviewers | Alaa Marshad checked peer startup. Wasan Majed reviewed the operations guide and evidence. |
| Reviewed revision | Wasan reviewed clean bundle \`288ef7938219cc926e5ddc4fdeffa9aee3891cd1\`, whose files matched working-branch commit \`7e7ec010116a73afef0e434635ac1904a1949ccb\`. The closure record is source commit \`a77a75ad1516a99d39e27c5f9a51f8c5186cd5ba\` and clean handoff commit \`5784234964bd42d5d6d74bdaa25cdb4d6313b807\`. |
| Evidence | \`E-A07-operations.txt\` records resource measurements, the isolated PostgreSQL and archive restore, the documented procedure rerun, and the team walkthrough. All three teammates confirmed understanding. |
| Review findings and fixes | The guide distinguishes the project budget from Open-Meteo limits and states the strict daily limit. The B05 test setup generates a test password. The shared bundle was cloned independently and its history was checked for the old test value. |
| Review decision | Alaa reported successful startup on her computer. Wasan accepted the corrected operations handoff on 2026-11-25 (Asia/Riyadh). |

## B07 — Source lineage and storage trade-offs review (RV-B07)

| Review item | Record |
| --- | --- |
| Task lead | Shaden Abdlgader |
| Reviewer | Alaa Marshad |
| Reviewed revision | `e421016aa4b45631704115a00eb27629b1edf20e` on `member-b-storage`. The verified delivery is `member-b07-revised.bundle`. |
| Review scope | Forecast and geographic sources, column lineage, aggregate inputs and coverage, and storage trade-offs. The forecast sample was 32°C. Its three contributing values of 30°C, 31°C and 32°C gave a moving average of 31°C. |
| Independent T14 | Amal Mustafa reran the test on `97de7c57101e85e88f618afc5ffe04d592e20665` in an isolated PostgreSQL container. `B07-T14-amal.log` records 576 forecast cells, four geographic references, matching SHA-256 and JSON pointers, and one passing test. Later changes cover documentation and evidence. |
| Review decision | Alaa Marshad approved the revised B07 handoff. Approval recorded on 2026-11-26 (Asia/Riyadh). |

## C05 — HTTP, database, and publication tests (RV-C05)

| Review item | Record |
| --- | --- |
| Task lead | Wasan Majed |
| Reviewer | Shaden Abdlgader |
| Reviewed revision | `b524675a7eef59bcea7beb8dbb965399dd370754` on `feature/C05-tests`. The acceptance record is packaged at `b9d72e86827327db72079823a4eab79f0d61d87e` in `member-c05-tests.bundle`. |
| Regression evidence | `E-C05.md` and `E-C05-test-run.txt` record T01–T09 on `8f52358` with 67 unit tests and 13 PostgreSQL integration tests passed. T09 verified rollback after an injected write failure and successful manifest export retry after a separate post-commit failure. |
| T06 evidence | `demo-invalid --target test` ran on `7a17508` in `swm_test` with synthetic responses. The baseline published 576 cells. The degraded run published 575 cells and quarantined one humidity value. SQL confirmed the old value was excluded from the current publication. The dashboard observation is tracked with D04 using test run 3. |
| Review decision | Shaden Abdlgader accepted the reviewed C05 package. Acceptance was recorded on 2026-11-26 in `RV-C05.md`. |

## D02 — Consistent dashboard snapshot (RV-D02)

| Review item | Record |
| --- | --- |
| Task lead | Alaa Marshad |
| Reviewer | Shaden Abdlgader |
| Approved package | `5a8f502b5504291d5fa69bedfed3deb84e22477f` on `member-b-storage`. The verified bundle is `D02-member-b-storage.bundle`. |
| Tested code | `594c0b3715b6342b50d826af1a0c270b13d3317a`. `E-D02-snapshot.txt` records nine passing unit tests and the PostgreSQL 17.12 integration results. |
| T10 and error recovery | The read-only snapshot retained test publication 7 while publication 8 was committed. The next snapshot returned publication 8, and the normal dashboard path excluded both synthetic runs. The injected database error closed the transaction and the same connection read successfully afterwards. |
| T17 | `swm_reader` could read from `swm_test`, had no `INSERT` privilege on the table, and its write attempt was denied with SQLSTATE `42501`. |
| Review decision | Shaden Abdlgader accepted the reviewed package. The decision is recorded on 2026-11-27 in `RV-D02.md`. |

## D03 — Dashboard charts, filters, and automatic refresh (RV-D03)

| Review item | Record |
| --- | --- |
| Task lead | Alaa Marshad |
| Reviewer | Wasan Majed |
| Reviewed code | `0071a5caed27e0cdcf7ce9037a43b1f488423453` on `member-b-storage`. |
| Dashboard evidence | The temperature and humidity charts use the read-only database snapshot. The screenshots show Jeddah over 24 hours, Jeddah and Makkah over 48 hours, and the empty city selection. |
| Refresh and API evidence | The experiment at `146bd60` used `swm_test` with the `swm_reader` role. Run 18 appeared in the open dashboard about 27 seconds after publication. The monitor recorded zero attempts to connect to the weather service. |
| Tests | `E-D03-pytest.txt` records 35 passing tests at `0071a5c`, including checks that fixture cleanup stops before deleting data when the recorded database name or reference hour differs. |
| Review decision | Wasan Majed accepted D03 on 2026-11-29 (Asia/Riyadh). See RV-D03.md (original package: `../../D03/docs/evidence/RV-D03.md`) and the evidence index (original package: `../../D03/evidence/E-D03-README.txt`). |

## C06 — Analytics, consistent reads, and lineage tests (RV-C06)

| Review item | Record |
| --- | --- |
| Task lead | Wasan Majed |
| Reviewer | Alaa Marshad |
| Reviewed revision | `b334a93600fb963fb0822652ec0e27ca91a0322e`. |
| Delivery bundle | `C06-completed.bundle` at `77ee2ef6ef0f0e84e45f2aa4a4c2be10ef99a05e` on `integration/C06-combined`. Its 58 evidence files match `C06-updated-package` and all 57 listed SHA-256 checks passed. |
| Acceptance evidence | `E-C06-COMPLETION-REPORT.md` records expected and observed results for T10–T18, including the D02 snapshot evidence and PostgreSQL analytics results. |
| Independent T11 | Amal Mustafa restored run 71 on PostgreSQL 17.12. Table counts and SHA-256 hashes matched, and all 576 weather rows linked to the four verified raw files. The original result is in `C06-T11-amal.log`. |
| T16 concurrency | `T16-run-20261128-153317.log` records five passing PostgreSQL tests and zero requests from competing collectors. |
| Review decision | Alaa Marshad accepted C06 on 2026-11-28 (Asia/Riyadh). `RV-C06.md` records the decision and links the independent T11 restore evidence. |

## D04 — Heat thresholds, freshness, and coverage (RV-D04)

| Review item | Record |
| --- | --- |
| Task lead | Alaa Marshad |
| Reviewer | Shaden Abdlgader |
| Approved delivery | `member-d-d04.bundle` at `0deda7f76654ad3ebc53649860a7761bafd72b88` on `member-d-d04`. The tested source revision is `216e2408ad928d790860c8d7da586ee146e79c2d`. |
| Dashboard and SQL | `E-D04-README.txt` indexes the screenshots and SQL comparisons for the complete, incomplete, and synthetic T06 scenarios. All three recorded zero hourly rank mismatches. `E-D04-unittest.txt` records 23 passing tests. |
| Independent check | Amal Mustafa compared the dashboard with SQL on `216e240`. Run 2 showed Riyadh at 12/24 hours above 40 °C with first exceedance at 16:00 Saudi time. The incomplete fixture showed Makkah at 23/24 with heat hours and first exceedance unavailable. The synthetic T06 fixture showed 575/576 published cells and one quarantined humidity cell. `E-D04-peer-run-amal.md` records the check and links Amal’s screenshots by filename. |
| Review decision | Shaden Abdlgader compared the dashboard and SQL for the same run and approved D04 on 2026-11-29 (Asia/Riyadh). See `RV-D04.md` in the delivery folder. |

## D05 — Quality, isolation, and trace screen (RV-D05)

| Review item | Record |
| --- | --- |
| Task lead | Alaa Marshad |
| Reviewer | Wasan Majed (recorded as Wasan Alharbi in RV-D05) |
| Reviewed revision | `2f4fa06c463014db714b139908964d9a92fa8030` on `d05-release-v2`. |
| Approved delivery | `D05-release.bundle` at `5841082b8fde1a240b4ea343e51886c139f96809`. The delivery includes the review record and uses the approved D04 revision `0deda7f` as its base. |
| T14 lineage | `E-D05.md` indexes the traces, request and response, SHA-256 checks, SQL, and screenshots. The isolated run 2 traced Makkah temperature to 30 °C and reproduced a three-hour mean of 31 °C from 30, 31, and 32 °C. |
| T06 quarantine | Run 3 on `swm_test` published 575 cells and quarantined one humidity value. The raw response hash and JSON pointer match the run 3 manifest and rejection record, and SQL shows the rejected cell is absent from the current publication. |
| T18 isolation | `E-D05-tests.txt` records 41 passing tests and 18/18 live checks. `E-D05-T18-demo-invalid-production.txt` records three refusals outside the allowed mode and database combination, with unchanged row counts. |
| Review decision | Wasan Majed accepted D05 on 2026-11-30 (Asia/Riyadh). `RV-D05.md` records the decision and the scope of the review. |

## I01 — Integrated pipeline from source to dashboard (RV-I01)

| Review item | Record |
| --- | --- |
| Integration coordinator | Alaa Marshad |
| Reviewer | Amal Mustafa |
| Reviewed and approved delivery | `I01-release.bundle` at `f4bb38f1c9e6699aed60c69b38405a05c411aeb1` on `i01-integration`. |
| Reviewed inputs | A06 `a928090`, B07 `e421016`, C05 `b9d72e8`, and D05 `e7dc025`. The merge history (original package: `../../I01/E-I01/E-I01-merge-history.txt`) records the integration. |
| Reproduction instructions and issues | README-I01.md (original package: `../../I01/README-I01.md`) explains how to restore the bundle and directs reviewers to the startup instructions and integration issue list in the checkout. |
| Final fixture results | The clean checkout at `f4bb38f` recorded 240 passing tests, 15 passing subtests, and 47 skipped tests. See the fixture log (original package: `../../I01/E-I01/E-I01-final-fixtures.txt`). |
| Live review and trace | Amal restored the bundle from Drive and ran the pipeline in isolated Docker containers. The review run published 576 cells with zero rejections and four forecast requests. The Makkah reading at 16:00 Saudi time was 32.1 °C in the chart, raw response, and SQL. All 38 trace checks passed. See E-I01 (original package: `../../I01/E-I01/E-I01.md`) and the review run log (original package: `../../I01/E-I01/review/RV-I01-run.txt`). |
| Review decision | Amal Mustafa accepted I01 on 2026-11-30 (Asia/Riyadh). See RV-I01.md (original package: `../../I01/RV-I01.md`). |

## I02 — Failure, quarantine, and recovery (RV-I02)

| Review item | Record |
| --- | --- |
| Assigned coordinator | Wasan Majed |
| Execution and evidence | Amal Mustafa |
| Reviewer | Shaden Abdlgader |
| Accepted delivery | I02-final.zip (original package: `../../I02-final.zip`). The package contains the approved I01 source at `f4bb38f1c9e6699aed60c69b38405a05c411aeb1`. |
| Fixture results | Amal reproduced T06–T10 and the T02 replay in isolated test databases. T06 published 575 of 576 cells and quarantined one humidity reading without filling the gap from stale data. The replay kept 576 unique keys, one publication, and the same row SHA-256. E-I02 (original package: `../../I02/E-I02/E-I02.md`) |
| Reproduction guide | I02 operations guide (original package: `../../I02/docs/operations.md#reproduce-i02-failure-and-quarantine-checks`) |
| Review decision | Shaden reviewed and accepted the package, as confirmed by Amal. The acceptance was recorded on 2026-11-30 (Asia/Riyadh). RV-I02.md (original package: `../../I02/RV-I02.md`) |

## I03 — Persistence, backup, and recovery (RV-I03)

| Review item | Record |
| --- | --- |
| Coordinator and verification | Amal Mustafa |
| Reviewer | Alaa Marshad |
| Approved delivery | I03-approved.zip (original package: `../../I03-approved.zip`) contains `I03-release.bundle` on `i03-recovery` at `f04bdc3ca915395d4e3c0d96dd6b8a958ef4fc5d`. |
| Restart and isolated restore | The restart reused the same PostgreSQL volume. The restore in a separate test database matched all four table hashes, 576 stored rows, the latest publication Run 3, and the SHA-256 hashes for 42 artifacts. E-I03 (original package: `../../I03/E-I03/E-I03.md`) |
| Independent reproduction | Alaa cloned and built v2 from the lock on macOS in 166 seconds, passed runtime checks, and independently matched the restore SQL and artifact hashes. Peer run (original package: `../../I03/E-I03/peer-mac/PEER-run.txt`) |
| Finding and resolution | Amal committed the Dockerfile permissions fix, README, and operations guide, then built the committed bundle and passed the application checks on WSL. Release verification (original package: `../../I03/E-I03/I03-release-check.txt`) |
| Final decision | Alaa verified the committed bundle and hashes, closed the finding, and approved `f04bdc3ca915` on 2026-12-01 (Asia/Riyadh). RV-I03.md (original package: `../../I03/RV-I03.md`) |

## C07 — Evidence audit and grading coverage (RV-C07)

| Review item | Record |
| --- | --- |
| Executor | Wasan Majed (C) |
| Reviewer | Amal Mustafa (A) |
| Approved package | `Wasan (C)/C07-approved.zip` in the shared OneDrive project. SHA-256 `43ab23376b461c9c6728f2c32a9624eaa323ee9fbe075e25941ddfd391b03545`. |
| Audit evidence | The package contains 97 manifest records, 34 coverage rows, and 18 mapped screenshots. All 133 recorded SHA-256 checks matched. |
| Evidence review | The audit includes the English D05 T06 screenshots and SQL from the same rerun. The coverage matrix records source evidence limitations and downstream deliverables. The package includes the four members' walkthrough. |
| Final decision | Amal accepted the revised C07 audit on 2026-12-01 (Asia/Riyadh). The decision is recorded in `C07/reviews/RV-C07.txt` inside the approved package. |

## D06 — Engineering report and code appendix (RV-D06)

| Review item | Record |
| --- | --- |
| Executor | Alaa Marshad (D) |
| Reviewers | Shaden Abdlgader (B), assigned reviewer, and Amal Mustafa (A), second review |
| Approved package | `Alaa (D)/D06` in the shared OneDrive project. The verified D06 ZIP has SHA-256 `291dcaffc921ed1c3d04af9917448c839aa5b93cb3b11d81548ecdf99a29995e`. |
| Report and appendix | The report includes the corrected six-relationship ER diagram, updated C07 status and T01 references, and a saved table of contents. All 85 indexed files match the I03 release commit `f04bdc3ca915395d4e3c0d96dd6b8a958ef4fc5d`. |
| Final decision | Shaden accepted the revised package and Amal confirmed her acceptance on 2026-12-01 (Asia/Riyadh). Both decisions are recorded in `D06/report/RV-D06.md`. |
| I05 handoff | The package includes the revised `docs/er.svg`. The current repository contains the six-relationship diagram and indexed implementation excerpts. I05 content approval is recorded in the team completion record. |

## D07 — Presentation, live demonstration and questions (RV-D07)

| Review item | Record |
| --- | --- |
| Executor | Alaa Marshad (D) |
| Reviewer | Amal Mustafa (A) |
| Accepted package | `Alaa (D)/D07-approved.zip` in the shared OneDrive project. SHA-256 `39d18a5d2594f2a7f46e778f8db4fa34b7fffd35620e4dfa8c1dcaf25956786e`. |
| Technical verification | The updated demo passed on macOS and Amal’s Ubuntu/WSL laptop. For WSL Run 4, the dashboard and SQL showed Riyadh’s maximum at 29.4 °C with 24/24 hours of coverage and zero hours above 40 °C. |
| Rehearsal record | The team reported 15:00 for each of the two D07 rehearsals and 24 correct answers across both. |
| Decision and handoff | Amal accepted the D07 package on 2026-12-02 (Asia/Riyadh). The decision is in `D07/evidence/E-D07/E-D07.md`, section 8. The current presentation and discussion rehearsals are confirmed in the team completion record. |
