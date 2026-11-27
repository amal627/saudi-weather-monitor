"""D02: Read one consistent, read-only dashboard snapshot."""

from __future__ import annotations

import os
from typing import Any

try:  # Keep pure unit tests runnable without the optional DB driver installed.
    import psycopg
    from psycopg.rows import dict_row
except ModuleNotFoundError:  # pragma: no cover - exercised in minimal test envs
    psycopg = None
    dict_row = None


LATEST_PUBLISHED_SQL = """
SELECT run_id, kind, status, reference_hour, started_at, finished_at,
       published_at, expected_cells, accepted_cells, rejected_cells,
       inserted_cells, changed_cells, unchanged_cells,
       config_hash, config_snapshot, manifest_path
FROM public.ingestion_runs
WHERE kind = 'forecast'
  AND is_test = FALSE
  AND status IN ('published', 'published_with_quarantine')
  AND published_at IS NOT NULL
ORDER BY published_at DESC, run_id DESC
LIMIT 1
"""

LATEST_ATTEMPT_SQL = """
SELECT run_id, status, started_at, finished_at, published_at, error_details
FROM public.ingestion_runs
WHERE kind = 'forecast' AND is_test = FALSE
ORDER BY started_at DESC, run_id DESC
LIMIT 1
"""

# These views are all evaluated under the same PostgreSQL transaction snapshot.
VIEW_QUERIES = {
    "weather": "SELECT * FROM public.v_weather_enriched ORDER BY city_id, variable_id, valid_at",
    "hourly": "SELECT * FROM public.v_hourly_analytics ORDER BY city_id, variable_id, valid_at",
    "city_summary": "SELECT * FROM public.v_city_summary ORDER BY city_id",
    "daily": "SELECT * FROM public.v_daily_analytics ORDER BY city_id, variable_id, local_date",
}


class DashboardReadError(RuntimeError):
    """Raised when the dashboard cannot obtain a consistent snapshot."""


def dashboard_connection():
    """Open a connection using the read-only dashboard account."""
    if psycopg is None:
        raise DashboardReadError("psycopg is required to connect to PostgreSQL")
    required = ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise DashboardReadError(
            "Missing dashboard database settings: " + ", ".join(missing)
        )
    if os.environ["DB_USER"] != "swm_reader":
        raise DashboardReadError(
            "Dashboard connections must use the swm_reader account"
        )
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        connect_timeout=5,
        row_factory=dict_row,
    )


def read_dashboard_snapshot(conn) -> dict[str, Any]:
    """Return run metadata and all dashboard datasets from one short snapshot.

    The caller owns the connection. The transaction is always closed before
    this function returns, so no transaction remains open during UI rendering.
    """
    try:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                )
                cur.execute(LATEST_PUBLISHED_SQL)
                selected_run = cur.fetchone()
                cur.execute(LATEST_ATTEMPT_SQL)
                latest_attempt = cur.fetchone()

                datasets: dict[str, list[dict[str, Any]]] = {
                    name: [] for name in VIEW_QUERIES
                }
                if selected_run is not None:
                    for name, statement in VIEW_QUERIES.items():
                        cur.execute(statement)
                        datasets[name] = cur.fetchall()
                        # Guard against accidental view drift or an unexpected
                        # database state; never return mixed-run data.
                        if any(
                            row.get("run_id") != selected_run["run_id"]
                            for row in datasets[name]
                        ):
                            raise DashboardReadError(
                                f"{name} contains rows from another run"
                            )

                return {
                    "selected_run": selected_run,
                    "latest_attempt": latest_attempt,
                    **datasets,
                }
    except DashboardReadError:
        raise
    except Exception as exc:
        if psycopg is None or not isinstance(exc, psycopg.Error):
            raise
        raise DashboardReadError(
            "Unable to read a consistent dashboard snapshot"
        ) from exc


def load_dashboard_snapshot() -> dict[str, Any]:
    """Connect, read, and close; the UI never owns a live transaction."""
    try:
        with dashboard_connection() as conn:
            return read_dashboard_snapshot(conn)
    except DashboardReadError:
        raise
    except Exception as exc:
        if psycopg is None or not isinstance(exc, psycopg.Error):
            raise
        raise DashboardReadError(
            "Unable to connect to the dashboard database"
        ) from exc
