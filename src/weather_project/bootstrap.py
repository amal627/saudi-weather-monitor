"""Initialize verified city references using archived geocoding results."""

import json
import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from psycopg import Connection, Error
from psycopg.types.json import Jsonb
from requests import Session

from .city_store import (
    cached_city_ids,
    ensure_city_schema,
    insert_city_reference,
    start_city_bootstrap,
)
from .clients import RequestDeferred, RequestFailed
from .geocoding import (
    CityLookupError,
    archive_city_search,
    load_city_specs,
    select_archived_city,
)
from .settings import Settings


BOOTSTRAP_LOCK = 8352715031226


def _finish_run(conn: Connection, manifest: dict, path: Path, finished: datetime):
    published_at = finished if manifest["status"] == "published" else None
    conn.execute("""
        UPDATE public.ingestion_runs
        SET status = %s, finished_at = %s, published_at = %s,
            manifest_path = %s, manifest = %s, error_details = %s
        WHERE run_id = %s
    """, (
        manifest["status"], finished, published_at, path.as_posix(),
        Jsonb(manifest), Jsonb(manifest["error"]) if "error" in manifest else None,
        manifest["run_id"],
    ))


def _export_manifest(
    conn: Connection, settings: Settings, path: Path, manifest: dict
) -> None:
    target = settings.artifacts_dir / path
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as folder:
            staged = Path(folder) / target.name
            staged.write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.link(staged, target)
    except OSError as exc:
        manifest["artifact_export_warning"] = type(exc).__name__
        conn.execute(
            "UPDATE public.ingestion_runs SET manifest = %s WHERE run_id = %s",
            (Jsonb(manifest), manifest["run_id"]),
        )


def bootstrap_cities(
    conn: Connection,
    settings: Settings,
    project_root: Path,
    code_revision: str,
    *,
    session: Session | None = None,
) -> dict:
    """Populate all four city references and reuse a completed bootstrap."""
    if not conn.autocommit:
        raise ValueError("Bootstrap requires a connection with autocommit enabled")

    is_test = settings.run_mode == "test"
    target = "swm_test" if is_test else "swm"
    current = conn.execute("SELECT current_database()").fetchone()[0]
    if current != target:
        raise ValueError(f"Bootstrap mode requires database {target}")

    cities = load_city_specs(project_root / "config" / "cities.json")
    locked = conn.execute("SELECT pg_try_advisory_lock(%s)", (BOOTSTRAP_LOCK,)).fetchone()[0]
    if not locked:
        raise RuntimeError("City bootstrap is already running")

    try:
        ensure_city_schema(
            conn, project_root / "sql" / "migrations" / "002_city_provenance.sql"
        )
        cached = cached_city_ids(conn, cities, is_test=is_test)
        if cached:
            return {
                "status": "cached", "request_count": 0,
                "city_ids": list(cached), "cached_city_count": len(cached),
            }
        if is_test and session is None:
            raise ValueError("Test bootstrap requires an injected HTTP session")

        started = datetime.now(timezone.utc)
        snapshot = {
            "cities": [asdict(city) for city in cities],
            "source": "Open-Meteo Geocoding",
            "is_test": is_test,
        }
        run_id = start_city_bootstrap(
            conn, started_at=started, is_test=is_test,
            code_revision=code_revision, config_snapshot=snapshot,
        )
        path = Path("manifests") / f"bootstrap-{run_id}.json"
        manifest = {
            "run_id": run_id, "kind": "bootstrap", "is_test": is_test,
            "status": "running", "code_revision": code_revision,
            "started_at": started.isoformat(), "config_snapshot": snapshot,
            "manifest_path": path.as_posix(), "cities": [], "request_count": 0,
            "inserted_city_count": 0,
        }

        resolved = []
        try:
            for expected in cities:
                entry = {"city_id": expected.city_id, "query": expected.query}
                manifest["cities"].append(entry)
                try:
                    response = archive_city_search(
                        expected, run_id, settings, session=session
                    )
                except RequestFailed as exc:
                    manifest["request_count"] += len(exc.attempts)
                    entry["attempt_metadata_paths"] = [
                        attempt.metadata_path for attempt in exc.attempts
                    ]
                    raise

                manifest["request_count"] += response.attempt
                attempts = settings.artifacts_dir.glob(
                    f"raw/source=geocoding/city={expected.city_id}/"
                    f"date=*/run_id={run_id}/attempt=*/response-meta.json"
                )
                entry["attempt_metadata_paths"] = sorted(
                    p.relative_to(settings.artifacts_dir).as_posix() for p in attempts
                )
                entry.update(
                    raw_path=response.raw_path,
                    raw_sha256=response.raw_sha256,
                    retrieved_at_utc=response.retrieved_at_utc.isoformat(),
                )
                try:
                    city, decisions = select_archived_city(expected, response, settings)
                except CityLookupError as exc:
                    entry["candidates"] = list(exc.decisions)
                    raise
                entry["candidates"] = decisions
                entry["selected_json_pointer"] = city.json_pointer
                resolved.append((city, response))

            finished = datetime.now(timezone.utc)
            manifest.update(
                status="published", finished_at=finished.isoformat(),
                inserted_city_count=len(resolved),
            )
            with conn.transaction():
                for city, response in resolved:
                    insert_city_reference(conn, city, response, run_id)
                _finish_run(conn, manifest, path, finished)
        except Exception as exc:
            finished = datetime.now(timezone.utc)
            detail = {"type": type(exc).__name__}
            if isinstance(exc, (CityLookupError, RequestFailed)):
                detail["message"] = str(exc)
            if isinstance(exc, Error):
                detail["sqlstate"] = exc.sqlstate
            status = "deferred" if isinstance(exc, RequestDeferred) else "failed"
            if isinstance(exc, RequestDeferred):
                detail["next_allowed_at"] = exc.next_allowed_at.isoformat()
            manifest.update(
                status=status, finished_at=finished.isoformat(),
                inserted_city_count=0, error=detail,
            )
            _finish_run(conn, manifest, path, finished)
            _export_manifest(conn, settings, path, manifest)
            raise

        _export_manifest(conn, settings, path, manifest)
        return manifest
    finally:
        if not conn.closed:
            conn.execute("SELECT pg_advisory_unlock(%s)", (BOOTSTRAP_LOCK,))
