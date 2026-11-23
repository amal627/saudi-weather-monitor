"""Store verified city references and their geocoding provenance."""

import hashlib
import json
from datetime import datetime
from pathlib import Path

from psycopg import Connection
from psycopg.types.json import Jsonb

from .archive import ArchivedResponse
from .geocoding import CityReference, CitySpec


def ensure_city_schema(conn: Connection, migration_path: Path) -> bool:
    """Apply schema version 2 once and verify the city provenance constraints."""
    migration = migration_path.read_text(encoding="utf-8-sig")
    fingerprint = hashlib.sha256(migration.encode("utf-8")).hexdigest()

    with conn.transaction():
        conn.execute("LOCK TABLE public.swm_schema_version IN SHARE ROW EXCLUSIVE MODE")
        versions = dict(conn.execute(
            "SELECT version, schema_sha256 FROM public.swm_schema_version"
        ).fetchall())
        if set(versions) not in ({1}, {1, 2}):
            raise RuntimeError("Expected the B02 schema, with or without the A03 migration")

        applied = 2 not in versions
        if applied:
            conn.execute(migration)
            conn.execute(
                "INSERT INTO public.swm_schema_version (version, schema_sha256) "
                "VALUES (2, %s)",
                (fingerprint,),
            )
        elif versions[2] != fingerprint:
            raise RuntimeError("The installed A03 migration has a different SHA-256")

        constraints = {
            name for (name,) in conn.execute("""
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'public.cities'::regclass
            """)
        }
        if not {"cities_geo_run_id_fkey", "cities_geo_provenance_complete"} <= constraints:
            raise RuntimeError("City provenance constraints are missing")

    return applied


def insert_city_reference(
    conn: Connection,
    city: CityReference,
    response: ArchivedResponse,
    run_id: int,
) -> None:
    """Insert a verified city and link it to its original archived response."""
    if (
        response.raw_path is None
        or response.raw_sha256 is None
        or response.retrieved_at_utc is None
    ):
        raise ValueError("A city reference requires a complete archived response")

    conn.execute("""
        INSERT INTO public.cities (
            city_id, name, latitude, longitude, timezone, country_code,
            feature_code, admin_region, source_record, geo_run_id,
            geo_retrieved_at, geo_raw_path, geo_raw_sha256
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (
        city.city_id, city.name, city.latitude, city.longitude, city.timezone,
        city.country_code, city.feature_code, city.admin_region,
        Jsonb(city.source_record), run_id, response.retrieved_at_utc,
        response.raw_path, response.raw_sha256,
    ))


def cached_city_ids(
    conn: Connection, cities: tuple[CitySpec, ...], *, is_test: bool
) -> tuple[int, ...]:
    """Return the approved city IDs when a complete bootstrap is stored."""
    rows = conn.execute("""
        SELECT c.city_id, c.name, c.country_code, c.feature_code,
               c.geo_run_id, r.kind, r.status, r.is_test
        FROM public.cities AS c
        LEFT JOIN public.ingestion_runs AS r ON r.run_id = c.geo_run_id
    """).fetchall()
    if not rows:
        return ()

    names = {city.city_id: city.name for city in cities}
    actual = {row[0]: row[1] for row in rows}
    if actual != names:
        raise RuntimeError("Stored cities differ from the agreed city configuration")

    for city_id, _, country, feature, run_id, kind, status, test_run in rows:
        if (
            country != "SA"
            or not feature.startswith("PPL")
            or run_id is None
            or kind != "bootstrap"
            or status != "published"
            or test_run != is_test
        ):
            raise RuntimeError(f"Stored city {city_id} needs a provenance review")

    return tuple(city.city_id for city in cities)


def start_city_bootstrap(
    conn: Connection,
    *,
    started_at: datetime,
    is_test: bool,
    code_revision: str,
    config_snapshot: dict[str, object],
) -> int:
    """Create the audit record before fetching city search results."""
    serialized = json.dumps(config_snapshot, sort_keys=True, separators=(",", ":"))
    config_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    reference_hour = started_at.replace(minute=0, second=0, microsecond=0)
    return conn.execute("""
        INSERT INTO public.ingestion_runs (
            kind, is_test, status, reference_hour, started_at,
            code_revision, config_hash, config_snapshot
        )
        VALUES ('bootstrap', %s, 'running', %s, %s, %s, %s, %s)
        RETURNING run_id
    """, (
        is_test, reference_hour, started_at, code_revision,
        config_hash, Jsonb(config_snapshot),
    )).fetchone()[0]
