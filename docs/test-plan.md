# C01 – Quality Plan and Test Fixtures

## 1. Purpose

Prepare independent test fixtures and document expected results before implementation.

The test plan verifies:

* Forecast response structure and data contracts.
* Hourly timestamps, variables, and measurement units.
* Scalar validation and quarantine behavior.
* Data ingestion, replay, and revision handling.
* Database transaction and publication integrity.
* Retry, recovery, concurrency, and access control.
* Analytical correctness and data traceability.
* Test isolation and production data protection.

All modified fixtures and test executions must use an isolated test environment.

## 2. Baseline Fixture

The baseline fixture represents one complete test collection cycle.

### 2.1 Cities

The test collection includes four cities:

* Makkah (104515)
* Jeddah (105343)
* Riyadh (108410)
* Dammam (110336)

### 2.2 Forecast Window

* Forecast duration: 48 hours.
* Timestamp frequency: hourly.
* All cities use the same fixed UTC anchor.
* The forecast window contains 48 positions from the anchor through anchor + 47 hours.
* Timestamps must be strictly increasing.
* Consecutive timestamps must be exactly one hour apart.
* All four city responses must use the same forecast window.

### 2.3 Variables and Units

Each city response must contain the following hourly variables:

| Variable             | Unit |
| -------------------- | ---- |
| temperature_2m       | °C   |
| relative_humidity_2m | %    |
| apparent_temperature | °C   |

### 2.4 Expected Counts

* Cities: 4.
* Hourly timestamps per city: 48.
* Variables per timestamp: 3.
* Expected city-hour pairs: 192.
* Expected readings: 576.
* Baseline relative humidity values must be integers.
* Validation accepts both integers and decimals within the range 0–100%.
* Test fixtures must use `is_test = true`.

### 2.5 Expected Baseline Result

* 576 accepted readings.
* 0 rejected readings.
* 192 city-hour pairs.
* One complete forecast collection cycle.

## 3. Data Contract and Validation Rules

### 3.1 Forecast Response Structure

Each city response must provide:

* A valid hourly response object.
* An hourly time array containing exactly 48 timestamps.
* A temperature_2m array containing exactly 48 values.
* A relative_humidity_2m array containing exactly 48 values.
* An apparent_temperature array containing exactly 48 values.
* An hourly_units object declaring the expected measurement units.

The response must be associated with the correct city identifier and the common UTC forecast window.

### 3.2 Individual Reading Structure

An individual reading represents one value for:

* City.
* Weather variable.
* Valid UTC timestamp.
* Numeric measurement value.
* Measurement unit.
* Source and run provenance.

The business key is:

`(city_id, variable_id, valid_at)`

Numeric integers and floating-point values are allowed where appropriate.

Booleans, numeric strings, invalid numeric values, and values outside their permitted ranges must not be accepted as valid measurements.

### 3.3 Validation and Publication Rules

* Structural response errors reject the affected forecast envelope.
* Incorrect units reject the affected forecast envelope.
* Invalid individual scalar readings are quarantined when the response structure is valid.
* Valid readings remain eligible for publication when an individual scalar reading is quarantined.
* A rejected reading must not be silently replaced with an older value.
* Structural, API, or database failures must prevent publication of a partial batch.
* All four city business writes and the publication marker must commit atomically.

### 3.4 Error Catalog

Error codes must follow the implementation error catalog.

The documented humidity validation code is:

`humidity_out_of_range`

Other error identifiers must be confirmed against the implementation catalog before execution. Descriptive error categories in this plan do not establish new implementation error codes.

## 4. Test Scenarios

### T01 – Healthy Batch

Input:

A complete baseline fixture containing four cities, 48 hourly timestamps per city, and three weather variables.

Expected result:

On an empty swm_test database, expect 576 inserted, 576 accepted, and 0 rejected readings

### T02 – Replay Same Acquisition

Input:

Replay the exact same acquisition with the same run identity, original bytes, content hash, and capture time.

Expected result:

* The replay is a no-op.
* No duplicate business keys are created.
* Existing values and tracking information remain unchanged.
* No additional production publication is created.
* The original acquisition remains identifiable.

### T03 – Single Temperature Revision

Input:

Use a new test acquisition for the same forecast window as the baseline.

Change exactly one Makkah `temperature_2m` value by +2°C.

Expected result:

* Total expected readings: 576.
* Inserted readings: 0.
* Changed readings: 1.
* Unchanged readings: 575.
* Only the changed cell advances `last_changed_run_id`.
* All 576 accepted cells advance `last_seen_run_id`.
* The revision fixture remains separate from the baseline fixture.
* Run status: published.

### T04 – New Acquisition With Unchanged Values

Input:

Submit a new acquisition with a newer capture time but exactly the same forecast values and business keys.

Expected result:

* Changed readings: 0.
* Unchanged readings: 576.
* No new business values are inserted.
* `last_seen_run_id` advances for accepted cells.
* `last_changed_run_id` remains unchanged.
* The new acquisition remains separately identifiable.

### T05 – Forecast Window Moves Forward

Input:

Submit a new forecast window whose UTC anchor is one hour later than the previous anchor.

Expected result:

* The new forecast contains 48 hourly timestamps.
* The new window begins at the new anchor and ends at anchor + 47 hours.
* 12 new business keys are introduced across the four cities and three variables.
* Historical business-key count becomes 588.
* The current published snapshot contains 576 readings.
* Hours outside the current forecast window are excluded from the current snapshot.

### T06 – Scalar Quarantine

Input:

Use the humidity-150 fixture with one relative humidity reading set to 150 at index 7 for one city.

Run the test using the isolated `swm_test` database.

Expected result:

* The invalid reading is rejected and quarantined.
* Accepted readings: 575.
* Rejected readings: 1.
* Error code: `humidity_out_of_range`.
* Run status: published_with_quarantine.
* The value 150 is not stored as a valid business reading.
* A previous value must not silently fill the rejected cell in the current snapshot.
#### Null Value Fixture

Input:

Use the `null-value.json` fixture with one weather reading set to null.

Expected result:

* Accepted readings: 575.
* Quarantined readings: 1.
* Run status: published_with_quarantine.
### T07 – Forecast Envelope and City Failure

Input:

Test the following structural and city-level failures independently:

* Missing required hourly array.
* Incorrect measurement unit.
* City request timeout.
* Timestamp gap using timestamp-gap.json.
Expected result:

* The failed forecast envelope is rejected.
* No partial business publication occurs.
* The previous successful publication remains unchanged.
* Failure details and available raw response evidence are preserved.
* The failure is identifiable in the run record.
* For the timestamp-gap fixture, the run status is failed.
* No new publication occurs.
* The previous successful publication remains available.
### T08 – Retry, Timeout, and Request Budget

Input:

Use mocked HTTP responses and an injected clock to test:

* HTTP 503 followed by HTTP 200.
* Request timeout.
* HTTP 400.
* HTTP 429 with a short Retry-After.
* HTTP 429 with a long Retry-After.

Expected result:

* Maximum of three attempts.
* Transient failures follow the retry policy.
* HTTP 400 ends the request without a retry.
* Every attempt is counted and recorded.
* `next_allowed_at` persists after restart.
* No unnecessary real external requests are made during fault tests.
* If Retry-After exceeds the time the cycle can wait, mark the run as deferred and persist next_allowed_at.
### T09 – Transaction and Commit Boundaries

Input:

Test two failure points independently:

1. A failure occurs during a multi-record database upsert.
2. Artifact export fails after a successful database commit.

Expected result:

For a database upsert failure:

* The entire transaction is rolled back.
* No partial business writes remain.
* The run is recorded as failed.

For an artifact export failure after commit:

* The successful publication remains committed.
* The export failure is recorded as a warning.
* Artifact export can be retried independently.

### T10 – Consistent Concurrent Reading

Input:

A reader starts reading publication A while a writer publishes publication B between paged read queries.

Expected result:

* The reader sees publication A consistently.
* The reader does not see a mixture of A and B.
* A subsequent read sees publication B completely.
* The dashboard uses a consistent read-only repeatable-read snapshot.

### T11 – Restart and Restore

Input:

Restart the containers and restore a backup into a separate test database.

Expected result:

* Required database records persist after restart.
* Counts and hashes match the expected values.
* The restored database contains the expected latest publication.
* Restore verification is performed independently by another teammate.
* Production data remains untouched.

### T12 – Analytical Correctness

Input:

Use controlled test values to verify rolling calculations, city ranking, and high-temperature exceedance calculations.

Expected result:

Rolling calculation:

* Input values: 30, 32, 34, 36.
* Three-hour rolling result at index 2: 32.
* Three-hour rolling result at index 3: 34.
Hourly change:

* The example has a +2°C change between consecutive hours.
* Across a missing hour, the hourly change is NULL.
City ranking:

* Four city values: 35, 35, 33, 31.
* Expected DENSE_RANK results: 1, 1, 2, 3.
* If one city is missing, coverage must be declared incomplete.

High-temperature exceedance:

* Hours +1 through +12: 35°C.
* Hours +13 through +24: 41°C.
* Threshold: 40°C.
* Expected exceedance hours: 12.
* First exceedance: anchor + 13 hours.

Missing analytical values must remain NULL when the required coverage is incomplete.

### T13 – Older Replay Must Not Downgrade Production

Input:

Attempt to submit an older acquisition after a newer successful publication.

Also attempt to use modified test fixtures against production.

Expected result:

* An older acquisition cannot become the latest publication.
* Older capture times cannot replace newer data.
* Modified fixtures cannot write to production.
* Production values and publication markers remain unchanged.
* Historical versions are reconstructed from raw archives and manifests.

### T14 – Value and Column Lineage

Input:

Select a dashboard value and trace it through its business key, run, raw archive, and transformation.

Expected result:

* The value can be traced to its city, variable, and valid timestamp.
* The associated run ID is identifiable.
* The raw archive pointer and hash are available.
* The SQL transformation is identifiable.
* The source hash matches the preserved raw bytes.
* Units and transformations are correct.
* The trace can be reproduced.

### T15 – City Selection and Metadata Cache

Input:

Test city metadata selection using the approved city reference records.

Expected result:

* Country selection is SA.
* The selected city ID matches the approved city record.
* Feature code and coordinates are validated against the city reference.
* Coordinates are finite and within valid bounds.
* Timezone metadata is available.
* City records are distinguished from airport records.
* Airport candidates are not selected as city records.
* A second bootstrap does not issue unnecessary metadata requests unless refresh is requested.

### T16 – Prevent Overlapping Collectors

Input:

Start one collector and attempt to start a second collector while the first is still running.

Expected result:

* The first collector obtains the session advisory lock.
* The second collector skips execution before making HTTP requests.
* The skipped collector makes zero external requests.
* After the lock is released, a new collector can run normally.
* A running collector is not incorrectly marked as abandoned.

### T17 – Database Constraints and Permissions

Input:

Attempt the following invalid database operations in the isolated test database:

* Duplicate primary key.
* Orphan foreign key.
* Relative humidity value of 150.
* NaN or Infinity.
* Non-hourly timestamp.
* INSERT using the dashboard read-only account.

Expected result:

* Database constraints reject invalid records.
* The read-only account cannot insert or modify data.
* Failed transactions are rolled back.
* Invalid data does not become published.
* Production remains untouched.

### T18 – Test Isolation and File Path Security

Input:

Test the following unsafe configurations:

* Invalid test execution with `RUN_MODE=production`.
* Path traversal using `../`.
* Symlink pointing outside the permitted artifacts directory.

Expected result:

* Unsafe operations fail before accessing or modifying protected data.
* Test fixtures cannot write to production.
* File paths remain inside permitted test artifact directories.
* Credentials and secrets are redacted from logs, UI, and submitted evidence.
* No production data is modified.

## 5. Fixture Classification

Fixtures must be classified as:

* Generated: created specifically for controlled testing.
* Captured source: preserved from an actual source response.

Generated fixtures and captured source responses must be stored separately.

Each fixture must identify:

* Fixture name.
* Source.
* Classification.
* Test scenario.
* Test flag.
* Expected result.

### 5.1 Independent City Responses

The four city responses must be prepared independently.
The combined test fixture must be converted into one independent response per city. Timestamps must be converted to Unix time in seconds while preserving intentional timestamp gaps and incorrect units.
Each response must:

* Identify the correct city and city ID.
* Use the same fixed UTC anchor.
* Contain exactly 48 hourly timestamps.
* Use the same hourly timestamp sequence as the other cities.
* Include all three required hourly variables.
* Declare the correct units.
* Preserve the original response structure.
* Use the city-specific unit when provided; otherwise, use the shared unit.
* Remain identifiable as a separate city response.

The agreed city reference records and request parameters must follow F03.

## 6. Fixture Manifest

The fixture manifest must record:

* Fixture name.
* Source.
* Classification.
* Test scenario identifier.
* Test flag (`is_test = true`).
* Expected result.
* Expected reading count.
* Expected accepted and rejected counts, where applicable.
* Expected inserted, changed, and unchanged counts for revision tests.
* Reviewer name.
* Review status.

Each completed review records the assigned reviewer, reviewed revision, evidence and explicit approval. Final decisions are indexed in `docs/review-log.md`.
## 7. Acceptance Criteria

* The baseline fixture represents four cities and 48 hours.
* The baseline contains 192 city-hour pairs.
* The baseline contains 576 readings.
* All four city responses use the same UTC forecast window.
* Every hourly array contains exactly 48 values.
* All three variables use the agreed units.
* Relative humidity values are integers.
* Every fixture has a known source and classification.
* Fixture names and internal `fixture_name` values are consistent.
* The humidity-150 fixture tests index 7.
* The timestamp-gap fixture contains one missing hour without a duplicated timestamp.
* The revision fixture changes exactly one temperature reading by +2°C.
* Expected results are documented before implementation tests are executed.
* All test fixtures run in an isolated test environment.
* Test fixtures do not modify production data.
* Evidence is retained for actual test execution and review.
* Reviewer approval is recorded only after actual review.

## 8. Review and Evidence Status

Reviewer: Alaa Marshad

Review status: reviewed

The reviewer must verify:

* Baseline fixture structure and expected counts.
* Fixture manifest completeness.
* Revision expected results.
* Invalid fixture scenarios.
* Test plan consistency with the project specifications.

Test execution status must be recorded separately from fixture validation and reviewer approval.

No test is considered passed until its execution evidence is available.
