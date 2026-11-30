"""B04: Transactional forecast upsert and lineage tracking."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from psycopg import Connection
from psycopg.rows import tuple_row


UPSERT_SQL = (
    Path(__file__).resolve().parents[2]
    / "sql"
    / "007_upsert.sql"
)


class BatchConflictError(ValueError):
    """An incoming batch conflicts with stored acquisition data."""


@dataclass(frozen=True)
class UpsertResult:
    inserted_cells: int = 0
    changed_cells: int = 0
    unchanged_cells: int = 0
    replayed: bool = False


def upsert_batch(
    conn: Connection,
    run_id: int,
    cells,
    *,
    is_test: bool,
) -> UpsertResult:
    """Apply accepted cells atomically within the caller's transaction."""

    cells = list(cells)
    target = "swm_test" if is_test else "swm"

    with conn.transaction():
        with conn.cursor(row_factory=tuple_row) as cur:
            cur.execute("SELECT current_database()")
            if cur.fetchone()[0] != target:
                raise ValueError("Database does not match run mode")

            # Serialize B04 writers for validation and upsert.
            cur.execute(
                "SELECT pg_advisory_xact_lock(%s)",
                (8352715031227,),
            )

            cur.execute("""
                SELECT kind, is_test, status, reference_hour,
                       manifest ->> 'b04_batch_sha256'
                FROM public.ingestion_runs
                WHERE run_id = %s
                FOR UPDATE
            """, (run_id,))

            run = cur.fetchone()

            if run is None:
                raise ValueError("Unknown ingestion run")

            kind, run_is_test, status, reference_hour, saved_hash = run

            if kind != "forecast" or run_is_test != is_test:
                raise ValueError("Run kind or mode mismatch")

            keys = set()
            pending = []
            inserted = changed = unchanged = 0

            for cell in cells:
                if str(cell.run_id) != str(run_id):
                    raise ValueError("Cell run ID mismatch")

                key = (
                    cell.city_id,
                    cell.variable_id,
                    cell.valid_at_utc,
                )

                if key in keys:
                    raise BatchConflictError("Duplicate batch key")

                keys.add(key)

                offset = (
                    cell.valid_at_utc - reference_hour
                ).total_seconds()

                if not 0 <= offset < 48 * 3600:
                    raise ValueError("Cell outside forecast window")

            # Stable fingerprint of accepted cells and provenance.
            payload = [
                [
                    cell.city_id,
                    cell.variable_id,
                    cell.valid_at_utc.isoformat(),
                    cell.value,
                    cell.unit,
                    cell.retrieved_at_utc.isoformat(),
                    cell.raw_path,
                    cell.raw_sha256,
                    cell.json_pointer,
                    str(cell.run_id),
                ]
                for cell in sorted(
                    cells,
                    key=lambda c: (
                        c.city_id,
                        c.variable_id,
                        c.valid_at_utc,
                    ),
                )
            ]

            batch_hash = hashlib.sha256(
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode("utf-8")
            ).hexdigest()

            if status in (
                "published",
                "published_with_quarantine",
            ):
                if saved_hash != batch_hash:
                    raise BatchConflictError(
                        "Conflicting published replay"
                    )
                return UpsertResult(replayed=True)

            if saved_hash is not None and saved_hash != batch_hash:
                raise BatchConflictError(
                    "Conflicting repeated batch"
                )

            if status != "running":
                raise ValueError("Run is not eligible for upsert")

            for cell in cells:
                key = (
                    cell.city_id,
                    cell.variable_id,
                    cell.valid_at_utc,
                )

                cur.execute("""
                    SELECT value, unit, last_seen_at,
                           raw_path, raw_sha256, json_pointer,
                           last_seen_run_id,
                           value IS DISTINCT FROM %s
                    FROM public.weather_values
                    WHERE city_id = %s
                      AND variable_id = %s
                      AND valid_at = %s
                    FOR UPDATE
                """, (cell.value, *key))

                previous = cur.fetchone()

                if previous is None:
                    inserted += 1
                else:
                    (
                        old_value,
                        old_unit,
                        last_seen,
                        old_path,
                        old_hash,
                        old_pointer,
                        old_run,
                        value_changed,
                    ) = previous

                    if cell.retrieved_at_utc < last_seen:
                        raise BatchConflictError(
                            f"Older acquisition: {key}"
                        )

                    if cell.retrieved_at_utc == last_seen:
                        if (
                            value_changed
                            or cell.unit != old_unit
                            or cell.raw_path != old_path
                            or cell.raw_sha256 != old_hash
                            or cell.json_pointer != old_pointer
                        ):
                            raise BatchConflictError(
                                f"Conflicting acquisition: {key}"
                            )

                        if old_run != run_id:
                            raise BatchConflictError(
                                f"Capture belongs to another run: {key}"
                            )

                        unchanged += 1
                        continue

                    if value_changed:
                        changed += 1
                    else:
                        unchanged += 1

                pending.append({
                    "city_id": cell.city_id,
                    "variable_id": cell.variable_id,
                    "valid_at": cell.valid_at_utc,
                    "value": cell.value,
                    "unit": cell.unit,
                    "retrieved_at": cell.retrieved_at_utc,
                    "raw_path": cell.raw_path,
                    "raw_sha256": cell.raw_sha256,
                    "json_pointer": cell.json_pointer,
                    "run_id": run_id,
                })

            # No writes occur until all cells pass validation.
            statement = UPSERT_SQL.read_text(encoding="utf-8")

            for parameters in pending:
                cur.execute(statement, parameters)

                if cur.rowcount != 1:
                    raise BatchConflictError(
                        "Unexpected upsert result"
                    )

            cur.execute(
                '''
                UPDATE public.ingestion_runs
                SET manifest = jsonb_set(
                    COALESCE(manifest, '{}'::jsonb),
                    '{b04_batch_sha256}',
                    to_jsonb(%s::text),
                    true
                )
                WHERE run_id = %s
                ''',
                (batch_hash, run_id),
            )

            return UpsertResult(
                inserted_cells=inserted,
                changed_cells=changed,
                unchanged_cells=unchanged,
            )


# B05: Forecast publication lifecycle

from contextlib import contextmanager
from datetime import datetime, timezone

from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from .manifest import (
    serialize_manifest,
    quarantine_payload,
    write_artifact_atomic,
)


FORECAST_LOCK = 8352715031227


class CollectorBusyError(RuntimeError):
    """Another forecast collector holds the session lock."""


def _require_idle_connection(conn, *, is_test):
    """Require the correct database and no open transaction."""

    if type(is_test) is not bool:
        raise ValueError("Invalid test flag")

    if not conn.autocommit:
        raise ValueError("B05 requires an autocommit connection")

    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Connection must be idle")

    expected = "swm_test" if is_test else "swm"

    actual = conn.execute(
        "SELECT current_database()"
    ).fetchone()[0]

    if actual != expected:
        raise ValueError("Database does not match run mode")


@contextmanager
def forecast_cycle_lock(conn, *, is_test):
    """Hold a session advisory lock across the forecast cycle."""

    _require_idle_connection(conn, is_test=is_test)

    locked = conn.execute(
        "SELECT pg_try_advisory_lock(%s)",
        (FORECAST_LOCK,),
    ).fetchone()[0]

    if not locked:
        raise CollectorBusyError(
            "Another forecast collector is active"
        )

    try:
        yield
    finally:
        if not conn.closed:
            if conn.info.transaction_status != TransactionStatus.IDLE:
                conn.rollback()

            conn.execute(
                "SELECT pg_advisory_unlock(%s)",
                (FORECAST_LOCK,),
            )



def _require_forecast_lock(conn):
    """Verify that this session owns the forecast lock."""

    held = conn.execute("""
        SELECT EXISTS (
            SELECT 1
            FROM pg_locks
            WHERE locktype = 'advisory'
              AND pid = pg_backend_pid()
              AND granted
              AND mode = 'ExclusiveLock'
              AND objsubid = 1
              AND classid::bigint = (%s::bigint >> 32)
              AND objid::bigint =
                  (%s::bigint & 4294967295)
        )
    """, (FORECAST_LOCK, FORECAST_LOCK)).fetchone()[0]

    if not held:
        raise RuntimeError(
            "Forecast session lock is required"
        )


def abandon_interrupted_forecasts(conn, *, is_test):
    """Close incomplete runs only after acquiring the forecast session lock."""
    _require_idle_connection(conn, is_test=is_test)
    _require_forecast_lock(conn)

    rows = conn.execute("""
        UPDATE public.ingestion_runs
        SET status = 'abandoned',
            finished_at = clock_timestamp(),
            error_details = COALESCE(error_details, '{}'::jsonb) || %s
        WHERE kind = 'forecast'
          AND is_test = %s
          AND status = 'running'
          AND published_at IS NULL
        RETURNING run_id
    """, (Jsonb({"error_type": "CollectorInterrupted",
                 "error_code": "previous_lock_owner_gone"}), is_test)).fetchall()
    return sorted(row[0] for row in rows)


def start_forecast_run(
    conn,
    *,
    reference_hour,
    started_at,
    is_test,
    code_revision,
    config_snapshot,
):
    """Commit the running audit record before network requests."""

    _require_idle_connection(conn, is_test=is_test)
    _require_forecast_lock(conn)

    if reference_hour.utcoffset() is None:
        raise ValueError("Reference hour must be timezone-aware")

    if started_at.utcoffset() is None:
        raise ValueError("Start time must be timezone-aware")

    reference_hour = reference_hour.astimezone(timezone.utc)
    started_at = started_at.astimezone(timezone.utc)

    if (
        reference_hour.minute
        or reference_hour.second
        or reference_hour.microsecond
    ):
        raise ValueError("Reference hour must be an exact UTC hour")

    if reference_hour != started_at.replace(
        minute=0, second=0, microsecond=0
    ):
        raise ValueError("Reference hour must match cycle start")

    serialized = json.dumps(
        config_snapshot,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )

    config_hash = hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()

    with conn.transaction():
        run_id = conn.execute("""
            INSERT INTO public.ingestion_runs (
                kind, is_test, status,
                reference_hour, started_at,
                code_revision, config_hash,
                config_snapshot, expected_cells
            )
            VALUES (
                'forecast', %s, 'running',
                %s, %s, %s, %s, %s, 576
            )
            RETURNING run_id
        """, (
            is_test,
            reference_hour,
            started_at,
            code_revision,
            config_hash,
            Jsonb(config_snapshot),
        )).fetchone()[0]

    return run_id


def fail_forecast_run(
    conn,
    run_id,
    *,
    is_test,
    error_details,
    status="failed",
):
    """Record a failed or deferred forecast after rollback."""

    _require_idle_connection(conn, is_test=is_test)
    _require_forecast_lock(conn)

    if not isinstance(error_details, dict):
        raise ValueError("Error details must be a dictionary")

    if status not in ("failed", "deferred"):
        raise ValueError("Invalid terminal audit status")

    if status == "deferred" and not error_details.get(
        "next_allowed_at"
    ):
        raise ValueError("Deferred run requires next_allowed_at")

    with conn.transaction():
        result = conn.execute("""
            UPDATE public.ingestion_runs
            SET status = %s,
                finished_at = clock_timestamp(),
                published_at = NULL,
                accepted_cells = 0,
                rejected_cells = 0,
                inserted_cells = 0,
                changed_cells = 0,
                unchanged_cells = 0,
                error_details = %s
            WHERE run_id = %s
              AND kind = 'forecast'
              AND is_test = %s
              AND status = 'running'
              AND published_at IS NULL
        """, (
            status,
            Jsonb(error_details),
            run_id,
            is_test,
        ))

        if result.rowcount != 1:
            raise ValueError(
                "Run is missing or cannot be marked failed"
            )


@dataclass(frozen=True)
class PublicationResult:
    run_id: int
    status: str
    expected_cells: int
    accepted_cells: int
    rejected_cells: int
    inserted_cells: int
    changed_cells: int
    unchanged_cells: int
    replayed: bool = False


def publish_batch(
    conn,
    run_id,
    batch,
    *,
    is_test,
    request_attempts=None,
):
    """Publish a complete validated forecast atomically."""

    from datetime import timedelta

    _require_idle_connection(conn, is_test=is_test)
    _require_forecast_lock(conn)

    replaying = False
    running = False

    try:
        with conn.transaction():
            row = conn.execute("""
                SELECT status, reference_hour, manifest,
                       started_at, code_revision,
                       config_hash, config_snapshot
                FROM public.ingestion_runs
                WHERE run_id = %s
                  AND kind = 'forecast'
                  AND is_test = %s
                FOR UPDATE
            """, (run_id, is_test)).fetchone()

            if row is None:
                raise ValueError("Unknown forecast run")

            replaying = row[0] in (
                "published",
                "published_with_quarantine",
            )

            if row[0] != "running" and not replaying:
                raise ValueError("Run is not eligible for publication")

            running = row[0] == "running"
            anchor = row[1]

            if str(batch.run_id) != str(run_id):
                raise ValueError("Batch run ID mismatch")

            if batch.is_test is not is_test:
                raise ValueError("Batch mode mismatch")

            if batch.reference_hour != anchor:
                raise ValueError("Batch reference hour mismatch")

            accepted = list(batch.accepted)
            rejected = list(batch.quarantine)

            expected_keys = {
                (city, variable, anchor + timedelta(hours=hour))
                for city in (104515, 105343, 108410, 110336)
                for variable in (1, 2, 3)
                for hour in range(48)
            }

            keys = []

            for cell in accepted + rejected:
                if str(cell.run_id) != str(run_id):
                    raise ValueError("Cell run ID mismatch")

                keys.append((
                    cell.city_id,
                    cell.variable_id,
                    cell.valid_at_utc,
                ))

            if len(keys) != 576 or set(keys) != expected_keys:
                raise ValueError("Incomplete or duplicate batch keys")

            if any(r.is_test is not is_test for r in rejected):
                raise ValueError("Quarantine mode mismatch")

            attempts = (
                {} if request_attempts is None
                else request_attempts
            )

            if not isinstance(attempts, dict):
                raise ValueError("Invalid request attempts")

            attempts = {
                str(city_id): paths
                for city_id, paths in attempts.items()
            }

            if not set(attempts).issubset(
                {"104515", "105343", "108410", "110336"}
            ):
                raise ValueError("Unknown city in request attempts")

            for paths in attempts.values():
                if not isinstance(paths, list) or not all(
                    isinstance(path, str) and path
                    for path in paths
                ):
                    raise ValueError("Invalid attempt metadata paths")

            rejected_payload = quarantine_payload(rejected)

            batch_hash = hashlib.sha256(
                serialize_manifest({
                    "manifest": batch.manifest,
                    "quarantine": rejected_payload,
                    "request_attempts": attempts,
                })
            ).hexdigest()

            counts = upsert_batch(
                conn,
                run_id,
                accepted,
                is_test=is_test,
            )

            if replaying:
                if not counts.replayed:
                    raise RuntimeError("Expected a no-op replay")

                saved = row[2] or {}

                if (
                    saved.get("b05_batch_sha256")
                    != batch_hash
                ):
                    raise BatchConflictError(
                        "Conflicting full publication replay"
                    )

                return PublicationResult(
                    run_id=run_id,
                    status=row[0],
                    expected_cells=576,
                    accepted_cells=len(accepted),
                    rejected_cells=len(rejected),
                    inserted_cells=0,
                    changed_cells=0,
                    unchanged_cells=0,
                    replayed=True,
                )

            if counts.replayed:
                raise ValueError("Unexpected replay of running batch")

            if (
                counts.inserted_cells
                + counts.changed_cells
                + counts.unchanged_cells
                != len(accepted)
            ):
                raise ValueError("Unbalanced publication counters")

            status = (
                "published_with_quarantine"
                if rejected else "published"
            )

            result = PublicationResult(
                run_id=run_id,
                status=status,
                expected_cells=576,
                accepted_cells=len(accepted),
                rejected_cells=len(rejected),
                inserted_cells=counts.inserted_cells,
                changed_cells=counts.changed_cells,
                unchanged_cells=counts.unchanged_cells,
            )

            finished = conn.execute(
                "SELECT clock_timestamp()"
            ).fetchone()[0].astimezone(timezone.utc)

            manifest_path = f"manifests/forecast-{run_id}.json"

            b04_hash = conn.execute("""
                SELECT manifest ->> 'b04_batch_sha256'
                FROM public.ingestion_runs
                WHERE run_id = %s
            """, (run_id,)).fetchone()[0]

            if not b04_hash:
                raise RuntimeError("Missing B04 batch fingerprint")

            manifest = dict(batch.manifest)

            manifest["cities"] = [
                {
                    **city,
                    "attempt_metadata_paths": attempts.get(
                        str(city["city_id"]),
                        [city["metadata_path"]],
                    ),
                }
                for city in batch.manifest["cities"]
            ]

            manifest["request_count"] = sum(
                len(city["attempt_metadata_paths"])
                for city in manifest["cities"]
            )

            manifest.update({
                "run_id": run_id,
                "kind": "forecast",
                "is_test": is_test,
                "reference_hour": anchor.astimezone(
                    timezone.utc
                ).isoformat(),
                "started_at": row[3].astimezone(
                    timezone.utc
                ).isoformat(),
                "finished_at": finished.isoformat(),
                "published_at": finished.isoformat(),
                "code_revision": row[4],
                "config_hash": row[5],
                "config_snapshot": row[6],
                "manifest_path": manifest_path,
                "b04_batch_sha256": b04_hash,
                "b05_batch_sha256": batch_hash,
                "quarantine": rejected_payload,
                "status": status,
                "expected_cells": result.expected_cells,
                "accepted_cells": result.accepted_cells,
                "rejected_cells": result.rejected_cells,
                "inserted_cells": result.inserted_cells,
                "changed_cells": result.changed_cells,
                "unchanged_cells": result.unchanged_cells,
            })

            updated = conn.execute("""
                UPDATE public.ingestion_runs
                SET status = %s,
                    finished_at = %s,
                    published_at = %s,
                    manifest_path = %s,
                    expected_cells = %s,
                    accepted_cells = %s,
                    rejected_cells = %s,
                    inserted_cells = %s,
                    changed_cells = %s,
                    unchanged_cells = %s,
                    manifest = %s::jsonb
                WHERE run_id = %s
                  AND status = 'running'
                  AND is_test = %s
            """, (
                result.status,
                finished,
                finished,
                manifest_path,
                result.expected_cells,
                result.accepted_cells,
                result.rejected_cells,
                result.inserted_cells,
                result.changed_cells,
                result.unchanged_cells,
                Jsonb(json.loads(serialize_manifest(manifest))),
                run_id,
                is_test,
            ))

            if updated.rowcount != 1:
                raise RuntimeError("Publication marker update failed")

    except Exception as exc:
        if running and not replaying:
            details = {
                "stage": "publication",
                "error_type": type(exc).__name__,
            }

            sqlstate = getattr(exc, "sqlstate", None)

            if sqlstate:
                details["sqlstate"] = sqlstate

            try:
                fail_forecast_run(
                    conn,
                    run_id,
                    is_test=is_test,
                    error_details=details,
                )
            except Exception as audit_exc:
                exc.add_note(
                    "Failure audit could not be committed: "
                    + type(audit_exc).__name__
                )

        raise

    return result


def export_forecast_artifacts(
    conn,
    run_id,
    settings,
    *,
    is_test,
):
    """Export committed artifacts without republishing values."""

    _require_idle_connection(conn, is_test=is_test)

    expected_mode = "test" if is_test else "production"

    if settings.run_mode != expected_mode:
        raise ValueError("Artifact mode mismatch")

    root = settings.artifacts_dir.resolve()

    if (root.name == "test") != is_test:
        raise ValueError("Artifact directory mode mismatch")

    row = conn.execute("""
        SELECT manifest, manifest_path
        FROM public.ingestion_runs
        WHERE run_id = %s
          AND kind = 'forecast'
          AND is_test = %s
          AND status IN (
              'published',
              'published_with_quarantine'
          )
          AND published_at IS NOT NULL
    """, (run_id, is_test)).fetchone()

    if row is None:
        raise ValueError("No committed forecast publication")

    manifest, relative_path = row

    if not manifest or not relative_path:
        raise ValueError("Missing committed manifest")

    def safe_target(relative):
        target = (root / relative).resolve()

        if not target.is_relative_to(root):
            raise ValueError("Artifact path escapes root")

        return target

    try:
        quarantine = manifest.get("quarantine", [])

        if quarantine:
            partition = quarantine[0]["valid_at_utc"][:10]

            quarantine_path = (
                f"quarantine/date={partition}/"
                f"run_id={run_id}/rejected.jsonl"
            )

            content = "".join(
                json.dumps(
                    record,
                    ensure_ascii=False,
                    sort_keys=True,
                    allow_nan=False,
                ) + "\n"
                for record in quarantine
            ).encode("utf-8")

            write_artifact_atomic(
                safe_target(quarantine_path),
                content,
            )

        write_artifact_atomic(
            safe_target(relative_path),
            serialize_manifest(manifest),
        )

    except (OSError, ValueError) as exc:
        conn.execute("""
            UPDATE public.ingestion_runs
            SET error_details = jsonb_set(
                COALESCE(error_details, '{}'::jsonb),
                '{artifact_export_warning}',
                %s::jsonb,
                true
            )
            WHERE run_id = %s
              AND is_test = %s
        """, (
            Jsonb({
                "error_type": type(exc).__name__,
                "retryable": True,
            }),
            run_id,
            is_test,
        ))

        return False

    conn.execute("""
        UPDATE public.ingestion_runs
        SET error_details = NULLIF(
            COALESCE(error_details, '{}'::jsonb)
                - 'artifact_export_warning',
            '{}'::jsonb
        )
        WHERE run_id = %s
          AND is_test = %s
    """, (run_id, is_test))

    return True


def _validate_artifact_settings(settings, *, is_test):
    """Validate artifact settings before starting collection."""

    if type(is_test) is not bool:
        raise ValueError("Invalid test flag")

    expected_mode = "test" if is_test else "production"

    if settings.run_mode != expected_mode:
        raise ValueError("Artifact mode mismatch")

    if (settings.artifacts_dir.resolve().name == "test") != is_test:
        raise ValueError("Artifact directory mode mismatch")


def publish_and_export(
    conn,
    run_id,
    batch,
    settings,
    *,
    is_test,
    request_attempts=None,
):
    """Commit publication before exporting local artifacts."""

    _require_idle_connection(conn, is_test=is_test)
    _require_forecast_lock(conn)

    _validate_artifact_settings(settings, is_test=is_test)

    result = publish_batch(
        conn,
        run_id,
        batch,
        is_test=is_test,
        request_attempts=request_attempts,
    )

    exported = export_forecast_artifacts(
        conn,
        run_id,
        settings,
        is_test=is_test,
    )

    return result, exported


def run_forecast_cycle(
    conn,
    settings,
    *,
    is_test,
    reference_hour,
    started_at,
    code_revision,
    config_snapshot,
    collect_and_transform,
):
    """Coordinate collection, validation and atomic publication."""

    from .clients import RequestDeferred
    from .schemas import EnvelopeError

    _validate_artifact_settings(settings, is_test=is_test)

    with forecast_cycle_lock(conn, is_test=is_test):

        run_id = start_forecast_run(
            conn,
            reference_hour=reference_hour,
            started_at=started_at,
            is_test=is_test,
            code_revision=code_revision,
            config_snapshot=config_snapshot,
        )

        try:
            batch, request_attempts = collect_and_transform(
                run_id,
                reference_hour,
            )

            _require_idle_connection(
                conn,
                is_test=is_test,
            )

        except Exception as exc:
            details = {
                "stage": "collection_or_validation",
                "error_type": type(exc).__name__,
            }

            if isinstance(exc, EnvelopeError):
                details["error_code"] = exc.code
                details["field_path"] = exc.field_path

                for key in (
                    "city_id",
                    "raw_path",
                    "raw_sha256",
                    "metadata_path",
                ):
                    value = getattr(exc, key, None)
                    if value is not None:
                        details[key] = value

            attempts = getattr(exc, "attempts", ())

            if attempts:
                details["attempt_metadata_paths"] = [
                    attempt.metadata_path
                    for attempt in attempts
                ]

            next_allowed = getattr(
                exc, "next_allowed_at", None
            )

            if next_allowed is not None:
                details["next_allowed_at"] = (
                    next_allowed.isoformat()
                )

            try:
                if (
                    conn.info.transaction_status
                    != TransactionStatus.IDLE
                ):
                    conn.rollback()

                fail_forecast_run(
                    conn,
                    run_id,
                    is_test=is_test,
                    error_details=details,
                    status=(
                        "deferred"
                        if isinstance(exc, RequestDeferred)
                        else "failed"
                    ),
                )

            except Exception as audit_exc:
                exc.add_note(
                    "Failure audit could not be committed: "
                    + type(audit_exc).__name__
                )

            raise

        return publish_and_export(
            conn,
            run_id,
            batch,
            settings,
            is_test=is_test,
            request_attempts=request_attempts,
        )
