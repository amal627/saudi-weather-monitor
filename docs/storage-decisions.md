
# Saudi Weather Monitor — Storage Decisions

**Task:** B01 — ER, DDL, and Storage Trade-offs  
**Database:** PostgreSQL (local)  
**Specification:** F03, version 1.0

## 1. Storage Architecture

The project uses four relational tables in PostgreSQL:

- `cities`: verified city reference information.
- `weather_variables`: variable identifiers, source field names, and units.
- `ingestion_runs`: collection run metadata, status, configuration, counters, and errors.
- `weather_values`: the latest accepted forecast values and their source references.

Raw API responses and quarantine records are retained as local files rather than additional core relational tables.

The final run manifest is stored durably in PostgreSQL as part of the same transaction that publishes accepted weather values and the final run status. After the transaction commits successfully, the manifest is exported to a local file under `artifacts/manifests/`.

## 2. Why Local PostgreSQL?

PostgreSQL provides:

- Primary keys and foreign keys to enforce relationships.
- Transactions for atomic publication of forecast data.
- SQL queries for dashboard metrics and analytics.
- A consistent database snapshot for dashboard reads.

The project runs locally without cloud hosting or an orchestration platform.

## 3. Latest State vs. Historical Archive

The `weather_values` table stores the latest accepted value for each unique combination of:

`(city_id, variable_id, valid_at)`

This combination is the composite primary key.

New accepted forecasts update the current record rather than creating a separate historical row for every collection run.

Historical forecast versions are reconstructed from archived raw API responses and manifests. Filtering the current `weather_values` table by an old run ID does not reconstruct the historical forecast.

## 4. Run Provenance

Each weather value keeps three foreign keys referencing `ingestion_runs(run_id)`:

- `first_seen_run_id`: the run when the value key was first accepted.
- `last_seen_run_id`: the most recent run that accepted the value key, even if its value was unchanged.
- `last_changed_run_id`: the most recent run that changed the value.

The corresponding timestamps follow the same rules.

Source traceability is preserved through `raw_path`, `raw_sha256`, and `json_pointer`.

## 5. Atomic Publication and Data Quality

The collector must publish the accepted values for all four cities and the final run status in one database transaction.

The final run manifest, accepted weather values, and final publication status must be committed atomically in the same PostgreSQL transaction. The manifest must contain the run metadata, counters, publication outcome, and references required for traceability.

After a successful database commit, the manifest is exported to the local filesystem. If the export fails, the database publication remains valid and must not be rolled back. The export failure is recorded as a warning and can be retried without republishing the weather values.

## 6. Dashboard Consistency

The dashboard reads the latest published, non-test forecast and its associated values using a read-only `REPEATABLE READ` transaction.

This prevents dashboard charts and metrics from mixing values from different publication snapshots.
The dashboard must display a weather value only when its `last_seen_run_id` matches the `run_id` of the published collection run currently being displayed.

Values from previous runs must not be included when they were not accepted in the displayed run. The dashboard must exclude test runs and read all associated data from the same consistent database snapshot.

## 7. Local File Storage

The approved storage paths are:

- `artifacts/raw/` — archived forecast and geocoding responses.
- `artifacts/manifests/` — collection run manifests.
- `artifacts/quarantine/` — rejected reading records.
- `artifacts/test/` — isolated test artifacts.

Archived responses retain source metadata and support reconstruction of older forecast versions.

## 8. ER and DDL Verification

The database schema is defined in `sql/001_schema.sql`.

The ER diagram is stored in `docs/er.svg`.

The four core tables were created in the local PostgreSQL database. A foreign-key inspection returned five relationships, including the three run-provenance links.

Evidence: `docs/evidence/B01-foreign-keys.png`.

## 9. Review Status

The F03 specification is recorded as approved in `docs/contracts.md` and `docs/decisions.md`.

B01 schema review with the assigned reviewer and relevant team members must be documented separately before final acceptance. This document does not claim that B01 review has already occurred.


---

## 10. B07 — Column-Level Lineage

The column lineage specification is maintained in
`docs/column-lineage.json`.

It documents the source, unit, transformation, business key,
and associated SQL views for 51 core table columns and
76 analytical view columns.

The implementation is maintained in
`src/weather_project/lineage.py`.

This is a project-specific lineage implementation.
It does not claim to implement or integrate OpenLineage.

### 10.1 Forecast Lineage

Each accepted forecast cell is identified by:

- City ID.
- Variable ID.
- Forecast validity timestamp in UTC.
- Selected publication run ID.

The trace connects the displayed value to the corresponding
archived forecast response, exact JSON pointer, original
request parameters, retrieval timestamp, and SHA-256 digest.

The original response bytes are verified before resolving
the JSON pointer.

The trace also checks the requested forecast window,
variable, unit, timestamp, city coordinates, and run mode.

Forecast validity time is distinct from retrieval time.

The original request coordinates are distinguished from
the coordinates returned by the forecast provider.

### 10.2 Geographic Lineage

Geographic metadata originates from the separately archived
Open-Meteo Geocoding dataset.

It is linked to its published bootstrap run rather than
the forecast publication run.

The geographic trace verifies:

- Bootstrap run identity and publication status.
- Historical bootstrap configuration and search query.
- Archived geocoding response and SHA-256 digest.
- Selected city record and exact JSON pointer.
- Bootstrap manifest source references.
- Stored geographic metadata.

The approved A03 city selection function is reused to
avoid duplicating city validation rules.

Canonical city names originate from the approved city
configuration preserved in the bootstrap run.

Forecast and geocoding are two datasets from one provider,
not two independent providers.

### 10.3 Analytical Lineage

An aggregate is not attributed to a single source cell.

Each analytical trace identifies its formula, selected run,
time window, expected inputs, available contributing cells,
missing business keys, and coverage.

Each available contributing cell has its own verified
forecast and geographic lineage.

The supported analytical groups are:

- Hourly moving averages, hourly changes, and city ranks.
- Next-24-hour heat indicators and heat rankings.
- Local daily averages, available-hour averages,
  daily maxima, and coverage ratios.

A three-hour moving average requires three consecutive
hourly cells.

An hourly change requires the immediately preceding hour.

Hourly city rankings require all four cities.

Heat indicators use the threshold preserved in the selected
run configuration. The reference hour is excluded and
hour +24 is included.

Hot-hour counts and first exceedance require complete
24-hour coverage and a numeric threshold.

Maximum temperature can be reported with partial coverage,
provided the coverage status remains visible.

Heat rankings require four comparable cities.

Daily analytics use Asia/Riyadh local dates derived from
the UTC forecast window. A full-day average requires
24 available hourly values.

Missing values are not replaced with stale observations.

### 10.4 Consistent Dashboard Snapshot

The B07 snapshot adapter reads the selected publication,
geographic references, accepted cells, and analytical views
within one read-only REPEATABLE READ transaction.

The complete forecast window is retained before applying
display filters, so analytical dependencies remain available.

Trace functions operate on the already selected snapshot
and do not independently select a newer publication.

Dashboard integration must use the same snapshot for both
display and trace operations.

The final integration interface requires coordination
and review with Member D.

## 11. Historical Reconstruction and Limitations

PostgreSQL stores the latest accepted state for each
forecast business key rather than every historical revision.

The first_seen, last_seen, and last_changed fields preserve
different lifecycle events but do not constitute a complete
version history.

An older forecast cannot be reconstructed by filtering
the current weather_values table by an old run ID.

Historical reconstruction requires:

1. Identify the intended historical run and its manifest.
2. Retrieve the original archived response files.
3. Verify each archived response against its SHA-256 digest.
4. Recover the historical configuration and code revision.
5. Reapply the corresponding transformation and validation
   rules to the archived response.
6. Recalculate analytical values using the historical
   accepted cells, window, and threshold.
7. Compare the reconstructed results with available
   historical manifests and quality evidence.

Reconstruction must occur in an isolated test or offline
environment without overwriting current production values.

Exact historical reproduction depends on the continued
availability of the raw files, metadata, manifests,
configuration, and relevant code revision.

A missing or corrupted archive limits reproducibility.

A matching SHA-256 digest verifies byte consistency with
the recorded digest. It does not independently establish
the authenticity or accuracy of the external provider.

The forecast represents model predictions, not verified
historical weather observations.

## 12. Storage Trade-offs

| Criterion | Local archive files | PostgreSQL |
|---|---|---|
| Original response preservation | Retains original response bytes | Stores transformed values and references |
| Querying | Requires file parsing | Supports SQL joins and analytical views |
| Integrity | SHA-256 and archive path checks | Keys, constraints, and transactions |
| Publication | Separate filesystem operations | Atomic relational publication |
| Historical versions | Retains archived acquisitions | Latest accepted state per business key |
| Operational cost | Requires disk management and backups | Requires local database administration |
| Recovery | Requires raw files and manifests | Requires database backups and recovery |

The hybrid design avoids duplicating every raw response
inside the relational database while retaining efficient
queries for dashboard analytics.

The trade-off is that complete traceability depends on
both database records and local archive availability.

Database backups and archive backups must therefore be
managed together.

The database and filesystem do not share a single
transaction. The durable database manifest is authoritative
for the committed publication, while filesystem manifest
export is a separate operation.

## 13. Archive Security and Test Isolation

Archive references must be relative to the configured
artifacts root.

Absolute paths, parent traversal, Windows-style paths,
and resolved paths outside the root are rejected.

Production tracing must not read isolated test artifacts.

Test execution must not overwrite production records
or production archives.

A missing file, invalid pointer, inconsistent metadata,
or SHA-256 mismatch causes trace verification to fail.

Lineage verification reads archived responses locally.
It does not require a new request to the weather provider.

## 14. B07 Verification and Review

B07 acceptance requires T14 verification of the business
key, selected run, source request, exact JSON pointer,
transformation, and matching SHA-256 digest.

Analytical lineage must additionally demonstrate the
formula, window, coverage, and all contributing inputs.

Execution evidence and independent reviewer verification
are recorded separately.

Member D must independently reproduce the selected trace
before final B07 acceptance.

This document does not claim that T14 or independent
review has already passed.
