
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
