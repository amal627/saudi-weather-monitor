# Saudi Weather Monitor — Data and Interface Specifications

**Version:** 1.0  
**Status:** Approved by the project team  
**Task lead:** Shaden Abdulqader  
**Task reviewer:** Amal Mustafa

The approved baseline and review are recorded in the [F03 decision record](decisions.md).

## 1. Data sources and forecast window

The team agreed to store one row per city, forecast hour, and weather variable. A complete collection cycle contains 4 cities × 48 hours = 192 city-hour pairs and 192 × 3 variables = 576 readings. The configured collection interval is one hour.

| Dataset | Provider | Role |
| --- | --- | --- |
| Forecast | Open-Meteo | Hourly model-based temperature, relative humidity, and apparent temperature forecasts. The requests use the verified city coordinates. |
| City reference | Open-Meteo Geocoding, using GeoNames-derived data | City identifiers, names, coordinates, administrative regions, and time zones. The project caches the verified reference after initialization and joins it to the forecast readings by city ID. |

These are two datasets from a single provider. The forecast dataset contains model estimates. [Open-Meteo Forecast API](https://open-meteo.com/en/docs) · [Open-Meteo Geocoding API](https://open-meteo.com/en/docs/geocoding-api)

| City | City ID | Geocoding search name |
| --- | ---: | --- |
| Makkah | 104515 | Mecca |
| Jeddah | 105343 | Jeddah |
| Riyadh | 108410 | Riyadh |
| Dammam | 110336 | Dammam |

Initialization accepts a geocoding result when its ID matches the expected city, its country code is `SA`, its feature code begins with `PPL`, and its coordinates and time zone are valid. The stored city reference includes its source record. A change in the reference is recorded as a new decision.

| Variable ID | Forecast API field | Unit |
| ---: | --- | --- |
| 1 | `temperature_2m` | °C |
| 2 | `relative_humidity_2m` | % |
| 3 | `apparent_temperature` | °C |

The IDs, field names, and units are recorded in [`config/variables.json`](../config/variables.json).

The collector fixes a single reference hour, `as_of_utc`, at the start of each cycle by rounding the current UTC time down to the hour. Each city's request uses the same `start_hour` and `end_hour`, from the reference hour through 47 hours later, inclusive. Forecast requests specify `timezone=GMT`, `timeformat=unixtime`, and `temperature_unit=celsius`. The response times are decoded as UTC instants. The dashboard displays them in `Asia/Riyadh`.

| Time field | Meaning |
| --- | --- |
| `as_of_utc` | The exact UTC hour that anchors the entire cycle and its analysis window. |
| `valid_at` | The exact UTC hour for which a particular reading is forecast. In the Python value contract it is named `valid_at_utc`. |
| `retrieved_at_utc` | The UTC time when the collector received the source response. |

### Request limits and timeouts

The collector makes four forecast requests in a normal hourly cycle, one per city. That is 96 forecast requests in a full day before retries. City initialization normally makes four geocoding requests, and subsequent cycles use the cached references.

| Collector setting | Project value |
| --- | ---: |
| HTTP connection timeout (`HTTP_CONNECT_TIMEOUT_SECONDS`) | 5 seconds |
| HTTP read timeout (`HTTP_READ_TIMEOUT_SECONDS`) | 20 seconds |
| Maximum attempts per request (`MAX_HTTP_ATTEMPTS`) | 3 total |
| Internal hourly budget (`API_INTERNAL_HOURLY_BUDGET`) | 60 requests per hour |
| Internal daily budget (`API_INTERNAL_DAILY_BUDGET`) | 500 requests per day |

Every HTTP attempt counts toward the internal budgets, including failed attempts and retries. The collector defers work when the budget is exhausted and records when it can resume. The budget values are project limits.

## 2. Interfaces between project components

| Operation | Input | Output |
| --- | --- | --- |
| `load_settings` | Local environment settings and project configuration | Validated `Settings` shared by the collector and its dependencies. |
| `resolve_cities` | `Settings` and the expected city IDs | Verified `CityReference` records. |
| `fetch_city_forecast` | City, UTC reference hour, run ID, and settings | `ArchivedResponse` for the city, with a traceable record of each HTTP attempt. |
| `validate_envelope` | Archived forecast response, expected city, and reference hour | `ValidEnvelope` or `EnvelopeError`. |
| `flatten_cells` | Valid envelope, verified city, and raw response reference | One `ValueCellInput` for each hour and variable. |
| `validate_cells` | Flattened value inputs | Accepted values, rejected values with reasons, and counts. |
| `publish_batch` | Run, accepted values, and manifest | `PublicationResult` for the full cycle. |
| `read_dashboard_snapshot` | City and time filters | One `DashboardSnapshot` with run metadata, values, summaries, freshness, and coverage. |
| `trace_cell` | City ID, variable ID, forecast hour, and selected snapshot | `TraceResult` linking the displayed value to its source. |

### Source response and value records

An `ArchivedResponse` records the URL, parameters, attempt number, response status, retrieval time, requested and returned coordinates when available, raw path, and SHA-256 hash. The collector preserves the response body before interpreting it as JSON. Each attempt has its own archive entry. If an attempt ends before a complete response arrives, the request and error are recorded with null response status, raw path, and raw hash. Response metadata retains the content type and content encoding where supplied.

A forecast envelope contains `hourly.time` and one hourly array for each of the three source fields. The hourly arrays must each contain 48 entries, with the expected units and the exact agreed UTC timestamps in increasing one-hour increments. Missing arrays, mismatched array lengths, incorrect units, or an incorrect window are envelope errors.

A normalized value contains `city_id`, `variable_id`, `valid_at_utc`, `value`, `unit`, `retrieved_at_utc`, `raw_path`, `raw_sha256`, `json_pointer`, and `run_id`. For example, `/hourly/relative_humidity_2m/7` identifies the eighth humidity value in its source response.

### Run manifest and quarantine

The run manifest records the run ID, kind, test flag, status, reference hour, start and finish times, publication time when applicable, code revision, configuration hash and snapshot, and the per-city request attempts and raw references. The manifest also records `expected_cells`, `accepted_cells`, `rejected_cells`, `inserted_cells`, `changed_cells`, `unchanged_cells`, and error details where applicable.

- For structurally valid input, expected = accepted + rejected.
- For a committed publication, accepted = inserted + changed + unchanged.

Each quarantine record carries the run ID, test flag, city and variable IDs, UTC forecast time, raw value, stable error code, error message, and its raw path, hash, and JSON pointer. For example, a synthetic relative humidity value of 150% results in `humidity_out_of_range`.

Raw forecast and geocoding responses are retained under `artifacts/raw/`, grouped by source, city, date, run, and attempt. Quarantine and manifests are kept under `artifacts/quarantine/` and `artifacts/manifests/`. Injected test data uses `artifacts/test/`. A raw value trace identifies its archived response and JSON pointer. A derived value trace identifies all contributing values and the formula used.

## 3. Validation and failure handling

| Condition | Contract behavior |
| --- | --- |
| Invalid configuration | The collector fails validation before making requests. |
| Missing city, unreadable JSON, or invalid forecast envelope | The cycle publishes nothing. The available response and failure reason remain available for diagnosis. |
| Invalid individual value in an otherwise valid envelope | The value is quarantined. Other accepted values can be published, with the rejected reading shown as missing for that cycle. |
| Temporary connection failure, timeout, or HTTP 502/503/504 | Up to three total attempts, with bounded retry delays. Each attempt counts toward the internal request budget. |
| HTTP 429 | The collector respects `Retry-After`. If the wait exceeds the cycle allowance, the cycle is deferred and `next_allowed_at` is recorded. |
| HTTP 400/401/403 or an invalid requested variable | The cycle records the error and stops retrying that request. |
| Database write failure | The publication transaction rolls back. The run audit record is updated separately and the previous publication remains available. |
| File export failure after a committed publication | Publication remains valid in the database. The run records `artifact_export_warning` and the file can be exported again. |

Value validation accepts finite JSON numbers, including integers and floating-point numbers, and checks units and supported city and variable IDs. Booleans, numeric strings, nulls, non-finite values, and humidity outside 0–100% are rejected. Values retain full precision for database comparisons.

| Run status | Meaning |
| --- | --- |
| `running` | The cycle has an audit record and is still in progress. |
| `published` | The four forecast envelopes and all expected values were accepted. |
| `published_with_quarantine` | The four envelopes were valid and the accepted values were published with one or more readings quarantined. |
| `failed` | A source, structural, transformation, or database error prevented publication. |
| `deferred` | A request budget or retry delay postponed the cycle. |
| `abandoned` | A prior cycle was interrupted and its collector is confirmed to be gone. |

## 4. Database and publication

| Table | Responsibility |
| --- | --- |
| `cities` | Verified city references and the source evidence for each city. |
| `weather_variables` | The three variable IDs, source field names, and units. The config's `id` maps to `variable_id`, and `code` maps to `source_key`. |
| `ingestion_runs` | Run metadata, status, configuration, counters, manifest, and errors. |
| `weather_values` | The latest accepted value for each unique `(city_id, variable_id, valid_at)` key and its run and raw-data references. |

`first_seen_run_id` records the first accepted appearance of a value key. `last_seen_run_id` advances when a new cycle accepts the key, even if its value is unchanged. `last_changed_run_id` advances when the value changes. The corresponding timestamps follow the same rules. Replaying the same completed acquisition has no effect. Older captures and conflicting values with the same capture time are rejected before they can publish over newer data. Earlier forecast versions are reconstructed from archived responses and manifests.

The collector holds a single PostgreSQL advisory lock for the cycle. The initial `running` audit record is committed before network requests. After validation, the accepted values for all four cities, final manifest, and publication status are committed together in one transaction. A structural, source, or database failure leaves the preceding publication intact.

The production database is `swm`. Altered fixtures and test replays use `swm_test` and `is_test=true`. Database initialization uses the admin account, collection uses the writer account, and the dashboard uses a read-only account.

## 5. Dashboard and analytics

The dashboard reads the latest published, non-test forecast run and its values in a short, read-only `REPEATABLE READ` transaction. The selected run, readings, summaries, and counters come from that same snapshot. A reading is part of the live view only if its `last_seen_run_id` matches the selected run. A quarantined value therefore stays missing in the current view.

| Dashboard area | Required display |
| --- | --- |
| Comparison | A temperature chart and a relative humidity chart, with city and time filters, Arabic labels, units, and chart times in Saudi Arabia time. |
| Heat results | The run's configured threshold, hot-hour count out of 24, first exceedance, maximum available temperature, coverage, and city ranking when the comparison is complete. |
| Data quality and traceability | Selected run and status, time of the latest successful retrieval, accepted and rejected counts, quarantine reasons, and a trace from a displayed value to its source. |

While the dashboard is open, it refreshes from PostgreSQL every 15–30 seconds or when it detects a new publication. Charts and metrics use PostgreSQL. The trace view can also open source files through read-only archive access. Freshness is based on how recently the collector retrieved the forecast. If collection fails, the last successful publication remains visible with its original retrieval time.

| Database view | Output |
| --- | --- |
| `v_weather_enriched` | Forecast values with their verified city and variable metadata. |
| `v_hourly_analytics` | Three-hour moving averages for complete three-hour windows, hour-to-hour changes for consecutive observations, and dense ranking when all four cities have the required value for the hour. Equal values share the same rank. |
| `v_city_summary` | All four cities with heat-threshold coverage, hot-hour count, first exceedance, and maximum available temperature for the selected run. |

The heat window covers the 24 hours after `as_of_utc`, excluding the reference hour and including the hour 24 hours later. A hot hour has an air temperature (variable ID 1) strictly above the threshold saved in the selected run’s configuration snapshot. The initial project threshold is 40 °C for educational analysis. A city with fewer than 24 required temperature readings shows incomplete heat coverage. Its full hot-hour count and first exceedance are null, and its maximum is labeled partial if shown. Coverage is computed per variable and window, so a missing humidity reading affects humidity coverage independently of temperature coverage.

## 6. Command-line interface

These are planned interfaces for the application image. Commands in the table use the entry point `python -m weather_project.cli`.

| Command or arguments | Contract |
| --- | --- |
| `init-db` | Initializes the database schema and roles with local admin settings. |
| `bootstrap-cities` | Resolves and verifies city references, archives the results, and populates the city table. |
| `collect-once` | Runs one forecast collection and publication cycle. |
| `collect-loop` | Runs hourly collection with one active collector and request-budget enforcement. |
| `status` | Reports the latest publication and run metadata without exposing credentials. |
| `replay --run-id <run-id> --target test` | Exercises replay on the isolated test database. |
| `demo-invalid --target test` | Exercises quarantine using an invalid test fixture in the isolated test database. |
| `trace --city <slug> --variable <source-key> --valid-at <UTC-hour>` | Traces one value from the current snapshot to its archived source. |

## 7. Planned acceptance examples

| Case | Expected result |
| --- | --- |
| Complete clean fixture | A clean run publishes 576 accepted readings across 192 city-hour pairs, with zero rejected readings. |
| Reprocess the same completed acquisition | The records, lineage, and latest production publication remain unchanged. |
| Shift the window by one hour | Twelve new keys enter the latest-state table, which then contains 588 keys after two clean runs. The current snapshot has 576 readings. |
| One invalid humidity reading | The run is published with quarantine. It has 575 accepted readings and one rejection, with the rejected reading absent from the live view. |
| Incomplete response for one city or failed database write | The latest published snapshot remains unchanged. |
| Reader active while a new forecast is published | One dashboard read sees the earlier run consistently. A later read can see the new run in full. |
| Trace a displayed value | The raw file hash and JSON pointer match the value’s source. |

These examples define the acceptance criteria for implementation and integration.
