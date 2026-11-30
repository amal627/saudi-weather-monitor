"""Collect and publish a single forecast cycle."""

from dataclasses import asdict
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path

from psycopg import Connection
from psycopg.rows import dict_row
from requests import Session

from .archive import ArchivedResponse
from .city_store import cached_city_ids
from .clients import fetch_city_forecast
from .db import run_forecast_cycle
from .geocoding import CityReference, load_city_specs
from .settings import Settings
from .transforms import transform_batch


def _load_city_references(
    conn: Connection, project_root: Path, *, is_test: bool
) -> dict[int, CityReference]:
    specs = load_city_specs(project_root / "config" / "cities.json")
    city_ids = cached_city_ids(conn, specs, is_test=is_test)
    if not city_ids:
        raise ValueError("Verified city references are missing. Run bootstrap-cities first.")

    rows = conn.execute("""
        SELECT c.city_id, c.name, c.latitude, c.longitude, c.timezone,
               c.country_code, c.feature_code, c.admin_region, c.source_record,
               (SELECT entry ->> 'selected_json_pointer'
                FROM jsonb_array_elements(r.manifest -> 'cities') AS items(entry)
                WHERE entry ->> 'city_id' = c.city_id::text)
        FROM public.cities AS c
        JOIN public.ingestion_runs AS r ON r.run_id = c.geo_run_id
        WHERE c.city_id = ANY(%s)
        ORDER BY c.city_id
    """, (list(city_ids),)).fetchall()
    cities = {row[0]: CityReference(*row) for row in rows}
    if set(cities) != set(city_ids) or any(
        not city.json_pointer for city in cities.values()
    ):
        raise ValueError("The stored city references have incomplete geocoding provenance")
    return cities


def _attempt_paths(
    root: Path, run_id: int, city_id: int, response: ArchivedResponse
) -> list[str]:
    attempts = sorted(
        path.relative_to(root).as_posix()
        for path in root.glob(
            f"raw/source=forecast/city={city_id}/"
            f"date=*/run_id={run_id}/attempt=*/response-meta.json"
        )
        if path.is_file() and path.resolve().is_relative_to(root)
    )
    if len(attempts) != response.attempt or response.metadata_path not in attempts:
        raise RuntimeError(f"Archived request attempts are incomplete for city {city_id}")
    return attempts


def collect_once(
    conn: Connection,
    settings: Settings,
    *,
    project_root: Path,
    code_revision: str,
    alert_threshold_c: float = 40.0,
    session: Session | None = None,
    started_at: datetime | None = None,
) -> dict:
    """Fetch the four city forecasts and hand a validated batch to the publisher."""
    is_test = settings.run_mode == "test"
    if is_test and session is None:
        raise ValueError("Test collection requires an injected HTTP session")
    if not isfinite(alert_threshold_c):
        raise ValueError("ALERT_THRESHOLD_C must be finite")

    started = started_at if started_at is not None else datetime.now(timezone.utc)
    if started.utcoffset() is None:
        raise ValueError("Collection start time must include a timezone")
    started = started.astimezone(timezone.utc)
    anchor = started.replace(minute=0, second=0, microsecond=0)
    config = {
        "source": "Open-Meteo Forecast API",
        "run_mode": settings.run_mode,
        "forecast_hours": settings.forecast_hours,
        "forecast_variables": list(settings.forecast_variables),
        "http_connect_timeout_seconds": settings.http_connect_timeout_seconds,
        "http_read_timeout_seconds": settings.http_read_timeout_seconds,
        "max_http_attempts": settings.max_http_attempts,
        "api_internal_hourly_budget": settings.api_internal_hourly_budget,
        "api_internal_daily_budget": settings.api_internal_daily_budget,
        "alert_variable_id": 1,
        "alert_threshold_c": alert_threshold_c,
        "display_timezone": "Asia/Riyadh",
    }

    def collect_and_transform(run_id: int, reference_hour: datetime):
        cities = _load_city_references(conn, project_root, is_test=is_test)
        responses = {}
        attempts = {}
        root = settings.artifacts_dir.resolve()

        for city_id, city in cities.items():
            response = fetch_city_forecast(
                city, reference_hour, run_id, settings, session=session
            )
            responses[city_id] = response
            attempts[city_id] = _attempt_paths(root, run_id, city_id, response)

        batch = transform_batch(
            responses,
            cities,
            reference_hour=reference_hour,
            run_id=str(run_id),
            is_test=is_test,
            artifacts_dir=settings.artifacts_dir,
        )
        return batch, attempts

    result, exported = run_forecast_cycle(
        conn,
        settings,
        is_test=is_test,
        reference_hour=anchor,
        started_at=started,
        code_revision=code_revision,
        config_snapshot=config,
        collect_and_transform=collect_and_transform,
    )
    manifest_path, request_count = conn.execute("""
        SELECT manifest_path, (manifest ->> 'request_count')::int
        FROM public.ingestion_runs
        WHERE run_id = %s
    """, (result.run_id,)).fetchone()
    return {
        **asdict(result),
        "reference_hour": anchor.isoformat(),
        "manifest_path": manifest_path,
        "request_count": request_count,
        "manifest_exported": exported,
        "artifact_export_warning": not exported,
    }


def forecast_status(conn: Connection, *, is_test: bool) -> dict:
    """Read the latest forecast attempt and latest publication in one snapshot."""
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        actual = cur.execute("SELECT current_database() AS name").fetchone()["name"]
        expected = "swm_test" if is_test else "swm"
        if actual != expected:
            raise ValueError("Database does not match run mode")

        latest_attempt = cur.execute("""
            SELECT run_id, status, reference_hour, started_at, finished_at,
                   error_details ->> 'error_type' AS error_type,
                   error_details ->> 'error_code' AS error_code,
                   error_details ->> 'next_allowed_at' AS next_allowed_at
            FROM public.ingestion_runs
            WHERE kind = 'forecast' AND is_test = %s
            ORDER BY run_id DESC
            LIMIT 1
        """, (is_test,)).fetchone()

        latest_publication = cur.execute("""
            SELECT run_id, status, reference_hour, published_at, manifest_path,
                   expected_cells, accepted_cells, rejected_cells,
                   inserted_cells, changed_cells, unchanged_cells,
                   error_details -> 'artifact_export_warning' AS artifact_export_warning
            FROM public.ingestion_runs
            WHERE kind = 'forecast' AND is_test = %s
              AND status IN ('published', 'published_with_quarantine')
              AND published_at IS NOT NULL
            ORDER BY published_at DESC, run_id DESC
            LIMIT 1
        """, (is_test,)).fetchone()

    return {
        "latest_attempt": latest_attempt,
        "latest_publication": latest_publication,
    }
