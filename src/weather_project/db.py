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
