"""D02 PostgreSQL integration tests: consistent snapshot (T10), DB error handling and reader permissions (T17)."""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from weather_project.dashboard_data import (
    LATEST_ATTEMPT_SQL,
    LATEST_PUBLISHED_SQL,
    VIEW_QUERIES,
    DashboardReadError,
    read_dashboard_snapshot,
)

CITY_ROWS = [
    (104515, "Makkah", 21.3891, 39.8579),
    (105343, "Jeddah", 21.4858, 39.1925),
    (108410, "Riyadh", 24.7136, 46.6753),
    (110336, "Dammam", 26.4207, 50.0888),
]

VARIABLES = {
    1: ("temperature_2m", "°C"),
    2: ("relative_humidity_2m", "%"),
    3: ("apparent_temperature", "°C"),
}
EXPECTED_CELLS = 4 * 3 * 48
TEST_DATABASE = "swm_test"
# Temporary copies of the B06 views that select is_test = TRUE runs only.
TEST_SCHEMA = "d02_test_views"
VIEWS_SQL = Path(__file__).resolve().parents[1] / "sql" / "003_views.sql"
REAL_FILTER = "is_test = FALSE"
TEST_FILTER = "is_test = TRUE"
THRESHOLD_C = 35
B_INCREMENT = 1.0
RIYADH = timezone(timedelta(hours=3))
VIEW_KEYS = {
    "weather": ("city_id", "variable_id", "valid_at"),
    "hourly": ("city_id", "variable_id", "valid_at"),
    "city_summary": ("city_id",),
    "daily": ("city_id", "variable_id", "local_date"),
}


def required(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit("Missing required environment variable: " + name)
    return value


def require_test_database(conn, who):
    """Return current_database(), refusing anything other than swm_test."""
    database = conn.execute("SELECT current_database()").fetchone()[0]
    if database != TEST_DATABASE:
        raise RuntimeError(
            "{} must be connected to {}, got {}".format(who, TEST_DATABASE, database)
        )
    return database


def fixture_value(variable_id, hour):
    """Round A value of one synthetic cell (round B adds B_INCREMENT)."""
    if variable_id == 1:
        # Crosses the 35 C threshold inside the next 24 hours in both rounds,
        # so hot_hours and first_exceedance differ between A and B.
        return 33.0 + hour / 10
    if variable_id == 2:
        return 50.0
    return 32.0 + hour / 10


def create_run(conn, reference_hour, published_at, started_at, inserted, changed):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.ingestion_runs
                (kind, is_test, status, reference_hour, started_at,
                 finished_at, published_at, expected_cells, accepted_cells,
                 rejected_cells, inserted_cells, changed_cells,
                 unchanged_cells, config_snapshot)
            VALUES
                ('forecast', TRUE, 'published', %s, %s, %s, %s,
                 %s, %s, 0, %s, %s, 0, %s::jsonb)
            RETURNING run_id
            """,
            (
                reference_hour,
                started_at,
                published_at,
                published_at,
                EXPECTED_CELLS,
                EXPECTED_CELLS,
                inserted,
                changed,
                '{{"alert_threshold_c": {}}}'.format(THRESHOLD_C),
            ),
        )
        return cur.fetchone()[0]


def insert_cities(conn):
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO public.cities
                (city_id, name, latitude, longitude, timezone,
                 country_code, feature_code, source_record)
            VALUES (%s, %s, %s, %s, 'Asia/Riyadh', 'SA', 'PPL', '{}'::jsonb)
            """,
            CITY_ROWS,
        )


def insert_weather_rows(conn, run_id, reference_hour, retrieved_at):
    rows = []
    for city_id, name, _, _ in CITY_ROWS:
        for variable_id, (source_key, unit) in VARIABLES.items():
            for hour in range(48):
                valid_at = reference_hour + timedelta(hours=hour)
                value = fixture_value(variable_id, hour)

                raw_path = "synthetic://D02/A/{}/{}/{}".format(
                    city_id, variable_id, hour
                )
                digest = hashlib.sha256(raw_path.encode()).hexdigest()
                rows.append(
                    (
                        city_id, variable_id, valid_at, value, unit,
                        retrieved_at, raw_path, digest,
                        "/hourly/{}".format(source_key),
                        run_id, run_id, run_id,
                        retrieved_at, retrieved_at, retrieved_at,
                    )
                )

    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO public.weather_values
                (city_id, variable_id, valid_at, value, unit, retrieved_at,
                 raw_path, raw_sha256, json_pointer, first_seen_run_id,
                 last_seen_run_id, last_changed_run_id, first_seen_at,
                 last_seen_at, last_changed_at)
            VALUES
                (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            rows,
        )


def to_test_sql(statement):
    """Flip the single is_test filter of a provider run query."""
    assert statement.count(REAL_FILTER) == 1, "Unexpected is_test filter"
    return statement.replace(REAL_FILTER, TEST_FILTER)


def build_fixture_views_sql(source):
    """B06 view definitions with only the schema and the is_test filter changed."""
    assert source.count(REAL_FILTER) == 3, (
        "Expected 3 is_test filters in 003_views.sql, found {}".format(
            source.count(REAL_FILTER)
        )
    )
    return source.replace(REAL_FILTER, TEST_FILTER).replace(
        "public.v_", TEST_SCHEMA + ".v_"
    )


def create_test_views(conn):
    conn.execute("CREATE SCHEMA " + TEST_SCHEMA)
    conn.execute(build_fixture_views_sql(VIEWS_SQL.read_text(encoding="utf-8")))
    conn.execute("GRANT USAGE ON SCHEMA {} TO swm_reader".format(TEST_SCHEMA))


TEST_QUERIES = {
    LATEST_PUBLISHED_SQL: to_test_sql(LATEST_PUBLISHED_SQL),
    LATEST_ATTEMPT_SQL: to_test_sql(LATEST_ATTEMPT_SQL),
}
TEST_QUERIES.update(
    {
        statement: statement.replace("public.", TEST_SCHEMA + ".")
        for statement in VIEW_QUERIES.values()
    }
)


class FixtureSourceCursor:
    """Point the provider's queries at test runs. Used by this script only."""

    def __init__(self, cursor):
        self.cursor = cursor

    def __enter__(self):
        self.cursor.__enter__()
        return self

    def __exit__(self, *args):
        return self.cursor.__exit__(*args)

    def execute(self, statement, *args, **kwargs):
        return self.cursor.execute(
            TEST_QUERIES.get(statement, statement), *args, **kwargs
        )

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()


class FixtureSourceConnection:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return self.conn.transaction()

    def cursor(self, **kwargs):
        return FixtureSourceCursor(self.conn.cursor(**kwargs))


def check_normal_path(reader_dsn, test_run_ids):
    """The unmodified dashboard path must not see either published test run."""
    with psycopg.connect(reader_dsn, row_factory=dict_row) as reader:
        snapshot = read_dashboard_snapshot(reader)

    for key in ("selected_run", "latest_attempt"):
        run = snapshot[key]
        assert run is None or run["run_id"] not in test_run_ids, (
            "Normal dashboard path returned a test run as " + key
        )
    for name in VIEW_QUERIES:
        assert not any(
            row["run_id"] in test_run_ids for row in snapshot[name]
        ), "Normal dashboard path returned test rows in " + name

    selected = snapshot["selected_run"]
    return {
        "test_runs_excluded": True,
        "selected_run_id": None if selected is None else selected["run_id"],
        "view_counts": {name: len(snapshot[name]) for name in VIEW_QUERIES},
    }


class PausingCursor:
    """Pause after the published-run query has established the reader snapshot."""

    def __init__(self, cursor, snapshot_ready, writer_done):
        self.cursor = cursor
        self.snapshot_ready = snapshot_ready
        self.writer_done = writer_done
        self.pause_after_fetch = False

    def __enter__(self):
        self.cursor.__enter__()
        return self

    def __exit__(self, *args):
        return self.cursor.__exit__(*args)

    def execute(self, statement, *args, **kwargs):
        self.pause_after_fetch = statement == LATEST_PUBLISHED_SQL
        return self.cursor.execute(statement, *args, **kwargs)

    def fetchone(self):
        row = self.cursor.fetchone()
        if self.pause_after_fetch:
            self.pause_after_fetch = False
            self.snapshot_ready.set()
            if not self.writer_done.wait(30):
                raise TimeoutError("Timed out waiting for concurrent publication")
        return row

    def fetchall(self):
        return self.cursor.fetchall()


class PausingConnection:
    def __init__(self, conn, snapshot_ready, writer_done):
        self.conn = conn
        self.snapshot_ready = snapshot_ready
        self.writer_done = writer_done

    def transaction(self):
        return self.conn.transaction()

    def cursor(self, **kwargs):
        return PausingCursor(
            self.conn.cursor(**kwargs),
            self.snapshot_ready,
            self.writer_done,
        )


def assert_snapshot(snapshot, expected_run_id):
    selected = snapshot["selected_run"]
    assert selected is not None, "No published run selected"
    assert selected["run_id"] == expected_run_id, (
        "Expected run {}, got {}".format(expected_run_id, selected["run_id"])
    )

    counts = {}
    for name in VIEW_QUERIES:
        rows = snapshot[name]
        counts[name] = len(rows)
        mismatched = [
            row.get("run_id")
            for row in rows
            if row.get("run_id") != expected_run_id
        ]
        assert not mismatched, (
            "{} mixed run IDs: expected {}, got {}".format(
                name, expected_run_id, mismatched[:5]
            )
        )

    attempt = snapshot["latest_attempt"]
    assert attempt is not None and attempt["run_id"] == expected_run_id, (
        "latest_attempt is not from run {}: {}".format(expected_run_id, attempt)
    )
    assert selected["accepted_cells"] == EXPECTED_CELLS
    assert selected["rejected_cells"] == 0
    return counts


def expected_view_rows(reference_hour, increment):
    """Expected B06 view values, computed from the fixture and not from the DB."""
    expected = {name: {} for name in VIEW_KEYS}
    hours = [reference_hour + timedelta(hours=h) for h in range(48)]

    for city_id, city_name, _, _ in CITY_ROWS:
        for variable_id, (_, unit) in VARIABLES.items():
            values = [fixture_value(variable_id, h) + increment for h in range(48)]
            days = {}

            for hour, valid_at in enumerate(hours):
                key = (city_id, variable_id, valid_at)
                expected["weather"][key] = {
                    "city_name": city_name,
                    "unit": unit,
                    "value": values[hour],
                }
                expected["hourly"][key] = {
                    "value": values[hour],
                    "moving_avg_3h": (
                        sum(values[hour - 2:hour + 1]) / 3 if hour >= 2 else None
                    ),
                    "hourly_change": (
                        values[hour] - values[hour - 1] if hour >= 1 else None
                    ),
                    # All four cities share the same values, so all rank first.
                    "city_rank": 1,
                    "moving_avg_coverage": min(hour + 1, 3),
                    "ranking_coverage": len(CITY_ROWS),
                    "ranking_complete": True,
                }
                local_date = valid_at.astimezone(RIYADH).date()
                days.setdefault(local_date, []).append(values[hour])

            for local_date, day in days.items():
                count = len(day)
                average = sum(day) / count
                status = "complete" if count == 24 else "partial"
                expected["daily"][(city_id, variable_id, local_date)] = {
                    "expected_day_hours": 24,
                    "expected_window_hours": count,
                    "available_hours": count,
                    "daily_coverage_ratio": count / 24,
                    "window_coverage_ratio": 1.0,
                    "window_coverage_complete": True,
                    "full_day_complete": count == 24,
                    "daily_average": average if count == 24 else None,
                    "available_hours_average": average,
                    "daily_status": status,
                    "daily_max_available": max(day),
                    "daily_max_status": status,
                }

        # City summary: temperature only, hours +1 to +24 inclusive.
        window = [
            (hours[h], fixture_value(1, h) + increment) for h in range(1, 25)
        ]
        hot = [valid_at for valid_at, value in window if value > THRESHOLD_C]
        expected["city_summary"][(city_id,)] = {
            "threshold_c": float(THRESHOLD_C),
            "expected_hours": 24,
            "available_hours": 24,
            "coverage_ratio": 1.0,
            "coverage_complete": True,
            "threshold_available": True,
            "hot_hours": len(hot),
            "first_exceedance": min(hot) if hot else None,
            "max_temperature": max(value for _, value in window),
            "max_temperature_status": "complete",
            "comparable_cities": len(CITY_ROWS),
            "city_rank": 1,
        }
    return expected


def assert_view_values(snapshot, reference_hour, increment):
    """Check every reading and indicator row of one round against the fixture."""
    checked = {}
    for name, wanted in expected_view_rows(reference_hour, increment).items():
        rows = {
            tuple(row[column] for column in VIEW_KEYS[name]): row
            for row in snapshot[name]
        }
        assert len(snapshot[name]) == len(rows), name + " has duplicate rows"
        assert rows.keys() == wanted.keys(), (
            "{}: expected {} rows, got {} (or different keys)".format(
                name, len(wanted), len(rows)
            )
        )
        values = 0
        for key, columns in wanted.items():
            for column, want in columns.items():
                got = rows[key][column]
                if isinstance(want, float):
                    matches = got is not None and math.isclose(
                        float(got), want, abs_tol=1e-6
                    )
                else:
                    matches = got == want
                assert matches, "{} {} {}: expected {}, got {}".format(
                    name, key, column, want, got
                )
                values += 1
        checked[name] = {"rows": len(rows), "values": values}
    return checked


class FailingCursor:
    """Replace one view query with SQL that PostgreSQL itself rejects."""

    def __init__(self, cursor):
        self.cursor = cursor

    def __enter__(self):
        self.cursor.__enter__()
        return self

    def __exit__(self, *args):
        return self.cursor.__exit__(*args)

    def execute(self, statement, *args, **kwargs):
        if statement == VIEW_QUERIES["hourly"]:
            statement = "SELECT 1 / 0"
        return self.cursor.execute(statement, *args, **kwargs)

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()


class FailingConnection:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return self.conn.transaction()

    def cursor(self, **kwargs):
        return FailingCursor(self.conn.cursor(**kwargs))


def check_db_error(reader_dsn, expected_run_id):
    """A real PostgreSQL error mid-snapshot is wrapped and the transaction closed."""
    with psycopg.connect(reader_dsn, row_factory=dict_row) as reader:
        try:
            read_dashboard_snapshot(
                FailingConnection(FixtureSourceConnection(reader))
            )
        except DashboardReadError as exc:
            cause = exc.__cause__
        else:
            raise AssertionError("The injected PostgreSQL error was not raised")

        assert isinstance(cause, psycopg.Error), repr(cause)
        assert cause.sqlstate == "22012", cause.sqlstate
        closed = reader.info.transaction_status == TransactionStatus.IDLE
        assert closed, "Transaction still open after the database error"

        # The same connection must be usable again.
        recovered = read_dashboard_snapshot(FixtureSourceConnection(reader))
        assert recovered["selected_run"]["run_id"] == expected_run_id

    return {
        "result": "PASS",
        "raised": "DashboardReadError",
        "sqlstate": cause.sqlstate,
        "transaction_closed": closed,
        "same_connection_reused_run_id": recovered["selected_run"]["run_id"],
    }


def check_t10(admin_dsn, reader_dsn):
    """Use read_dashboard_snapshot itself while a separate connection publishes B."""

    now = datetime.now(timezone.utc)
    reference_hour = now.replace(minute=0, second=0, microsecond=0)
    a_run_id = None
    b_run_id = None
    fixture_created = False
    views_created = False

    try:
        with psycopg.connect(admin_dsn) as admin:
            require_test_database(admin, "T10 admin")

            with admin.cursor() as cur:
                city_ids = [row[0] for row in CITY_ROWS]
                cur.execute(
                    "SELECT COUNT(*) FROM public.cities WHERE city_id = ANY(%s)",
                    (city_ids,),
                )
                existing_cities = cur.fetchone()[0]
                cur.execute(
                    "SELECT COUNT(*) FROM public.weather_values WHERE city_id = ANY(%s)",
                    (city_ids,),
                )
                existing_weather = cur.fetchone()[0]
                if existing_cities or existing_weather:
                    raise RuntimeError(
                        "Refusing to use fixture city IDs: existing cities={}, "
                        "weather rows={}".format(existing_cities, existing_weather)
                    )

            insert_cities(admin)
            fixture_created = True
            a_run_id = create_run(
                admin,
                reference_hour,
                now - timedelta(seconds=2),
                now - timedelta(minutes=2),
                inserted=EXPECTED_CELLS,
                changed=0,
            )
            insert_weather_rows(admin, a_run_id, reference_hour, now)
            create_test_views(admin)
        views_created = True

        snapshot_ready = threading.Event()
        writer_done = threading.Event()
        result_box = {}
        error_box = {}

        def reader_task():
            try:
                with psycopg.connect(reader_dsn, row_factory=dict_row) as reader:
                    result_box["snapshot_a"] = read_dashboard_snapshot(
                        PausingConnection(
                            FixtureSourceConnection(reader),
                            snapshot_ready,
                            writer_done,
                        )
                    )
                    result_box["closed_a"] = (
                        reader.info.transaction_status == TransactionStatus.IDLE
                    )
            except BaseException as exc:
                error_box["reader"] = exc

        thread = threading.Thread(target=reader_task, daemon=True)
        thread.start()

        if not snapshot_ready.wait(30):
            writer_done.set()
            thread.join(30)
            if "reader" in error_box:
                raise error_box["reader"]
            raise TimeoutError("Reader did not establish snapshot A")

        try:
            published_b_at = datetime.now(timezone.utc)
            with psycopg.connect(admin_dsn) as admin:
                b_run_id = create_run(
                    admin,
                    reference_hour,
                    published_b_at,
                    published_b_at - timedelta(seconds=1),
                    inserted=0,
                    changed=EXPECTED_CELLS,
                )
                with admin.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE public.weather_values
                        SET value = value + %s,
                            last_seen_run_id = %s,
                            last_changed_run_id = %s,
                            last_seen_at = %s,
                            last_changed_at = %s
                        WHERE first_seen_run_id = %s
                        """,
                        (B_INCREMENT, b_run_id, b_run_id, published_b_at,
                         published_b_at, a_run_id),
                    )
                    updated = cur.rowcount
                    if updated != EXPECTED_CELLS:
                        raise AssertionError(
                            "Round B updated {} cells, expected {}".format(
                                updated, EXPECTED_CELLS
                            )
                        )
        finally:
            writer_done.set()

        thread.join(30)
        if thread.is_alive():
            raise TimeoutError("Reader thread did not finish")
        if "reader" in error_box:
            raise error_box["reader"]

        # Before: snapshot A was read while B got committed; it must be all A.
        snapshot_a = result_box["snapshot_a"]
        counts_a = assert_snapshot(snapshot_a, a_run_id)
        checked_a = assert_view_values(snapshot_a, reference_hour, 0.0)
        assert result_box["closed_a"], "Reader transaction A is still open"

        # After: the next snapshot must be all B.
        with psycopg.connect(reader_dsn, row_factory=dict_row) as reader:
            snapshot_b = read_dashboard_snapshot(FixtureSourceConnection(reader))
            closed_b = reader.info.transaction_status == TransactionStatus.IDLE

        counts_b = assert_snapshot(snapshot_b, b_run_id)
        checked_b = assert_view_values(snapshot_b, reference_hour, B_INCREMENT)
        assert closed_b, "Reader transaction B is still open"
        if counts_a != counts_b:
            raise AssertionError(
                "View row counts changed between complete rounds: "
                "{} != {}".format(counts_a, counts_b)
            )

        def before_after(view, index, columns):
            return {
                column: {
                    "A": snapshot_a[view][index][column],
                    "B": snapshot_b[view][index][column],
                }
                for column in columns
            }

        first_city = snapshot_a["city_summary"][0]["city_id"]
        with psycopg.connect(admin_dsn) as admin:
            flags = admin.execute(
                "SELECT is_test FROM public.ingestion_runs "
                "WHERE run_id = ANY(%s) ORDER BY run_id",
                ([a_run_id, b_run_id],),
            ).fetchall()
        assert [row[0] for row in flags] == [True, True], (
            "Both fixture runs must be is_test = TRUE"
        )
        normal_path = check_normal_path(reader_dsn, {a_run_id, b_run_id})

        t10 = {
            "result": "PASS",
            "fixture_runs_is_test": [row[0] for row in flags],
            "normal_dashboard_path": normal_path,
            "snapshot_a_run_id": snapshot_a["selected_run"]["run_id"],
            "published_b_run_id": b_run_id,
            "next_snapshot_run_id": snapshot_b["selected_run"]["run_id"],
            "round_a_view_counts": counts_a,
            "round_b_view_counts": counts_b,
            "round_b_updated_cells": updated,
            "round_a_values_checked": checked_a,
            "round_b_values_checked": checked_b,
            "sample_city_id": first_city,
            "weather_sample": before_after("weather", 0, ["value"]),
            "hourly_sample": before_after(
                "hourly", 2, ["value", "moving_avg_3h", "hourly_change"]
            ),
            "city_summary_sample": before_after(
                "city_summary",
                0,
                ["hot_hours", "first_exceedance", "max_temperature"],
            ),
            "daily_sample": before_after(
                "daily", 0, ["available_hours_average", "daily_max_available"]
            ),
            "reader_transaction_closed": result_box["closed_a"] and closed_b,
        }
        return {"T10": t10, "DB_ERROR": check_db_error(reader_dsn, b_run_id)}

    finally:
        if views_created:
            with psycopg.connect(admin_dsn) as admin:
                admin.execute("DROP SCHEMA {} CASCADE".format(TEST_SCHEMA))
        if fixture_created:
            with psycopg.connect(admin_dsn) as admin:
                with admin.cursor() as cur:
                    cur.execute(
                        "DELETE FROM public.weather_values WHERE city_id = ANY(%s)",
                        ([row[0] for row in CITY_ROWS],),
                    )
                    run_ids = [r for r in (a_run_id, b_run_id) if r is not None]
                    if run_ids:
                        cur.execute(
                            "DELETE FROM public.ingestion_runs WHERE run_id = ANY(%s)",
                            (run_ids,),
                        )
                    cur.execute(
                        "DELETE FROM public.cities WHERE city_id = ANY(%s)",
                        ([row[0] for row in CITY_ROWS],),
                    )


def check_t17(reader_dsn):
    """Verify reader identity, SELECT access, and SQLSTATE 42501 on INSERT."""

    class UnexpectedWriteAllowed(Exception):
        pass

    with psycopg.connect(reader_dsn, autocommit=True) as reader:
        current_user = reader.execute(
            "SELECT current_user"
        ).fetchone()[0]
        if current_user != "swm_reader":
            raise AssertionError(
                "T17 connected as {}, expected swm_reader".format(current_user)
            )

        # Must pass before any write is attempted.
        current_database = require_test_database(reader, "T17 reader")

        has_insert = reader.execute(
            "SELECT has_table_privilege("
            "current_user, 'public.ingestion_runs', 'INSERT')"
        ).fetchone()[0]
        if has_insert is not False:
            raise AssertionError(
                "swm_reader has INSERT privilege on public.ingestion_runs"
            )

        read_count = reader.execute(
            "SELECT COUNT(*) FROM public.v_weather_enriched"
        ).fetchone()[0]

        sqlstate = None
        try:
            with reader.transaction():
                reader.execute(
                    """
                    INSERT INTO public.ingestion_runs
                        (kind, is_test, status, reference_hour, started_at)
                    VALUES ('forecast', TRUE, 'running', now(), now())
                    """
                )
                raise UnexpectedWriteAllowed()
        except UnexpectedWriteAllowed:
            reader.rollback()
            raise AssertionError(
                "T17 failed: INSERT unexpectedly succeeded; transaction rolled back"
            )
        except psycopg.Error as exc:
            sqlstate = exc.sqlstate
            reader.rollback()

        rollback_performed = (
            reader.info.transaction_status == TransactionStatus.IDLE
        )
        assert rollback_performed, "T17 transaction is still open"

        if sqlstate != "42501":
            raise AssertionError(
                "T17 expected SQLSTATE 42501, got {!r}".format(sqlstate)
            )

    return {
        "result": "PASS",
        "current_user": current_user,
        "current_database": current_database,
        "has_insert_privilege": has_insert,
        "read_succeeded": True,
        "weather_view_rows_read": read_count,
        "write_rejected": True,
        "sqlstate": sqlstate,
        "rollback_performed": rollback_performed,
    }


def main():
    admin_dsn = required("D02_ADMIN_DSN")
    reader_dsn = required("D02_READER_DSN")

    with psycopg.connect(admin_dsn) as conn:
        version = conn.execute("SHOW server_version").fetchone()[0]
        if not version.startswith("17."):
            raise RuntimeError("Expected PostgreSQL 17, got " + version)
        require_test_database(conn, "Admin")
    with psycopg.connect(reader_dsn) as conn:
        require_test_database(conn, "Reader")

    print("PostgreSQL:", version, flush=True)
    results = check_t10(admin_dsn, reader_dsn)
    results["T17"] = check_t17(reader_dsn)
    for name, result in results.items():
        print(name + ":")
        print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
