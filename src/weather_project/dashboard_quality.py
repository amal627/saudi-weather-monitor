"""D05 data reader for the quality/trace screen.

Same pattern as D02 (weather_project.dashboard_data): the caller passes a connection from
dashboard_data.dashboard_connection() (swm_reader only); one
transaction with SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY; closed before the UI renders.
Production picks the run with D02's own LATEST_PUBLISHED_SQL, so both screens always show the same run.
Test mode (swm_test, T06/I02 demos) picks the latest published is_test run; the views only serve
non-test runs, so in test mode the screen reads base tables and has no moving-average row.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

from weather_project import dashboard_data
from weather_project.artifacts_access import redact
from weather_project.dashboard_data import DashboardReadError

try:  # psycopg exists in the image; tests can run with fakes
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover
    psycopg, dict_row = None, None

EXPECTED_DB = {"production": "swm", "test": "swm_test"}
SET_SNAPSHOT_SQL = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
SESSION_SQL = """SELECT current_database() AS db, current_user AS usr,
       current_setting('transaction_isolation') AS iso, current_setting('transaction_read_only') AS ro,
       has_table_privilege('weather_values', 'INSERT') AS can_insert,
       has_table_privilege('ingestion_runs', 'UPDATE') AS can_update"""
TEST_PUBLISHED_SQL = """SELECT run_id FROM ingestion_runs
WHERE is_test AND status IN ('published', 'published_with_quarantine')
ORDER BY published_at DESC, run_id DESC LIMIT 1"""
RUN_SQL = "SELECT * FROM ingestion_runs WHERE run_id = %s"
HISTORY_SQL = """SELECT run_id, kind, is_test, status, reference_hour, started_at, finished_at, published_at,
       expected_cells, accepted_cells, rejected_cells, error_details
FROM ingestion_runs WHERE is_test = %s ORDER BY started_at DESC LIMIT 24"""
CITIES_SQL = "SELECT * FROM cities ORDER BY city_id"
GEO_RUNS_SQL = """SELECT run_id, kind, is_test, status, published_at, manifest
FROM ingestion_runs WHERE run_id = ANY(%s)"""
CELLS_SQL = """SELECT wv.*, v.source_key
FROM weather_values wv JOIN weather_variables v ON v.variable_id = wv.variable_id
WHERE wv.last_seen_run_id = %s ORDER BY wv.city_id, wv.variable_id, wv.valid_at"""
ENRICHED_SQL = """SELECT run_id, city_id, variable_id, valid_at, value, unit, raw_path, raw_sha256, json_pointer
FROM public.v_weather_enriched"""
HOURLY_SQL = """SELECT run_id, city_id, variable_id, valid_at, moving_avg_3h, moving_avg_coverage
FROM public.v_hourly_analytics"""
VIEWDEF_SQL = "SELECT pg_get_viewdef('public.v_weather_enriched'::regclass, true) AS enriched, pg_get_viewdef('public.v_hourly_analytics'::regclass, true) AS hourly"


class ModeGuardError(Exception):
    """RUN_MODE, database and artifacts root disagree; nothing is read."""


def load_lineage(path: str | None = None) -> dict:
    p = Path(path or os.environ.get("LINEAGE_PATH", "docs/column-lineage.json"))
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def check_mode(run_mode: str, db_name: str) -> None:
    if run_mode not in EXPECTED_DB:
        raise ModeGuardError(f"RUN_MODE must be production or test, got {run_mode!r}")
    if db_name != EXPECTED_DB[run_mode]:
        raise ModeGuardError(f"RUN_MODE={run_mode} requires database {EXPECTED_DB[run_mode]}, got {db_name}")


def read_quality_snapshot(conn, run_mode: str) -> dict:
    check_mode(run_mode, os.environ.get("DB_NAME", EXPECTED_DB.get(run_mode, "")))  # before any query
    is_test = run_mode == "test"
    cursor_kw = {"row_factory": dict_row} if dict_row else {}
    errors = (psycopg.Error,) if psycopg else ()
    try:
        with conn.transaction():
            with conn.cursor(**cursor_kw) as cur:
                cur.execute(SET_SNAPSHOT_SQL)
                cur.execute(SESSION_SQL)
                session = cur.fetchone()
                check_mode(run_mode, session["db"])
                cur.execute(TEST_PUBLISHED_SQL if is_test else dashboard_data.LATEST_PUBLISHED_SQL)
                picked = cur.fetchone()
                run = None
                if picked:
                    cur.execute(RUN_SQL, (picked["run_id"],))
                    run = cur.fetchone()
                cur.execute(HISTORY_SQL, (is_test,))
                history = [redact(r) for r in cur.fetchall()]  # error_details sanitized
                cur.execute(CITIES_SQL)
                cities = {r["city_id"]: r for r in cur.fetchall()}
                geo_ids = sorted({c["geo_run_id"] for c in cities.values() if c.get("geo_run_id") is not None})
                geo_runs = {}
                if geo_ids:
                    cur.execute(GEO_RUNS_SQL, (geo_ids,))
                    geo_runs = {r["run_id"]: r for r in cur.fetchall()}
                cells, hourly, view_sql, enriched = [], {}, {}, {}
                if run:
                    cur.execute(CELLS_SQL, (run["run_id"],))
                    cells = cur.fetchall()
                    if not is_test:
                        cur.execute(ENRICHED_SQL)
                        for r in cur.fetchall():
                            if r["run_id"] != run["run_id"]:
                                raise DashboardReadError("v_weather_enriched returned a row from another run")
                            enriched[(r["city_id"], r["variable_id"], int(r["valid_at"].timestamp()))] = r
                        cur.execute(HOURLY_SQL)
                        for r in cur.fetchall():
                            if r["run_id"] != run["run_id"]:
                                raise DashboardReadError("v_hourly_analytics returned a row from another run")
                            hourly[(r["city_id"], r["variable_id"], int(r["valid_at"].timestamp()))] = r
                        cur.execute(VIEWDEF_SQL)
                        v = cur.fetchone()
                        view_sql = {"v_weather_enriched": v["enriched"], "v_hourly_analytics": v["hourly"]}
    except errors as exc:
        raise DashboardReadError("could not read a consistent dashboard snapshot (D05)") from exc

    if run is not None and bool(run["is_test"]) != is_test:
        raise ModeGuardError("selected run is_test does not match RUN_MODE")
    return {"db_name": session["db"], "session": session, "run_mode": run_mode, "run": run, "history": history,
            "cities": cities, "geo_runs": geo_runs, "cells": cells, "hourly": hourly, "enriched": enriched,
            "b07_module": importlib.util.find_spec("weather_project.lineage") is not None, "view_sql": view_sql, "lineage": load_lineage()}
