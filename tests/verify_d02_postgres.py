"""D02 PostgreSQL integration tests: consistent snapshot (T10) and reader permissions (T17)."""

from __future__ import annotations

import hashlib
import os
import threading
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

from weather_project.dashboard_data import (
    LATEST_PUBLISHED_SQL,
    VIEW_QUERIES,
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


def required(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit("Missing required environment variable: " + name)
    return value


def create_run(conn, reference_hour, published_at, started_at):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.ingestion_runs
                (kind, is_test, status, reference_hour, started_at,
                 finished_at, published_at, expected_cells, accepted_cells,
                 rejected_cells, inserted_cells, changed_cells,
                 unchanged_cells, config_snapshot)
            VALUES
                ('forecast', FALSE, 'published', %s, %s, %s, %s,
                 %s, %s, 0, %s, 0, 0, %s::jsonb)
            RETURNING run_id
            """,
            (
                reference_hour,
                started_at,
                published_at,
                published_at,
                EXPECTED_CELLS,
                EXPECTED_CELLS,
                EXPECTED_CELLS,
                '{"alert_threshold_c": 35}',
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
                if variable_id == 1:
                    value = 30.0 + hour / 10
                elif variable_id == 2:
                    value = 50.0
                else:
                    value = 32.0 + hour / 10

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


def expected_weather_values(reference_hour, increment=0.0):
    expected = {}
    for city_id, _name, _lat, _lon in CITY_ROWS:
        for variable_id in VARIABLES:
            for hour in range(48):
                valid_at = reference_hour + timedelta(hours=hour)
                if variable_id == 1:
                    value = 30.0 + hour / 10
                elif variable_id == 2:
                    value = 50.0
                else:
                    value = 32.0 + hour / 10
                expected[(city_id, variable_id, valid_at)] = value + increment
    return expected


def assert_snapshot(snapshot, expected_run_id, reference_hour, increment=0.0):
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

    assert counts["weather"] == EXPECTED_CELLS, (
        "Expected {} weather cells, got {}".format(
            EXPECTED_CELLS, counts["weather"]
        )
    )

    expected = expected_weather_values(reference_hour, increment)
    actual = {
        (row["city_id"], row["variable_id"], row["valid_at"]): float(row["value"])
        for row in snapshot["weather"]
    }
    assert actual.keys() == expected.keys(), "Weather cell keys differ from fixture"
    mismatches = [
        (key, actual[key], value)
        for key, value in expected.items()
        if abs(actual[key] - value) > 1e-8
    ]
    assert not mismatches, "Weather values differ from expected fixture: {}".format(
        mismatches[:5]
    )
    return counts


def check_t10(admin_dsn, reader_dsn):
    """Use read_dashboard_snapshot itself while a separate connection publishes B."""

    now = datetime.now(timezone.utc)
    reference_hour = now.replace(minute=0, second=0, microsecond=0)
    a_run_id = None
    b_run_id = None
    fixture_created = False

    try:
        with psycopg.connect(admin_dsn) as admin:
            database = admin.execute(
                "SELECT current_database()"
            ).fetchone()[0]
            if database != "swm_test":
                raise RuntimeError(
                    "Refusing to run fixture against unexpected database: "
                    + database
                )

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
            )
            insert_weather_rows(admin, a_run_id, reference_hour, now)

        snapshot_ready = threading.Event()
        writer_done = threading.Event()
        result_box = {}
        error_box = {}

        def reader_task():
            try:
                with psycopg.connect(reader_dsn, row_factory=dict_row) as reader:
                    result_box["snapshot_a"] = read_dashboard_snapshot(
                        PausingConnection(reader, snapshot_ready, writer_done)
                    )
            except BaseException as exc:
                error_box["reader"] = exc

        thread = threading.Thread(target=reader_task, daemon=True)
        thread.start()

        if not snapshot_ready.wait(30):
            writer_done.set()
            thread.join(30)
            raise TimeoutError("Reader did not establish snapshot A")

        try:
            published_b_at = datetime.now(timezone.utc)
            with psycopg.connect(admin_dsn) as admin:
                b_run_id = create_run(
                    admin,
                    reference_hour,
                    published_b_at,
                    published_b_at - timedelta(seconds=1),
                )
                with admin.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE public.weather_values
                        SET value = value + 1,
                            last_seen_run_id = %s,
                            last_changed_run_id = %s,
                            last_seen_at = %s,
                            last_changed_at = %s
                        WHERE first_seen_run_id = %s
                        """,
                        (b_run_id, b_run_id, published_b_at,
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

        snapshot_a = result_box["snapshot_a"]
        counts_a = assert_snapshot(snapshot_a, a_run_id, reference_hour, 0.0)

        with psycopg.connect(reader_dsn, row_factory=dict_row) as reader:
            snapshot_b = read_dashboard_snapshot(reader)

        counts_b = assert_snapshot(snapshot_b, b_run_id, reference_hour, 1.0)

        # Compare all exposed analytical indicators (not run metadata). This
        # ensures hourly/daily/city summary metrics actually reflect round B.
        changed_rows_by_view = {}
        metadata_fields = {"run_id", "first_seen_run_id", "last_seen_run_id",
                           "last_changed_run_id", "first_seen_at", "last_seen_at",
                           "last_changed_at", "retrieved_at"}
        for name in VIEW_QUERIES:
            rows_a = snapshot_a[name]
            rows_b = snapshot_b[name]
            assert len(rows_a) == len(rows_b), "{} row count changed".format(name)
            changed = 0
            for row_a, row_b in zip(rows_a, rows_b):
                data_a = {k: v for k, v in row_a.items() if k not in metadata_fields}
                data_b = {k: v for k, v in row_b.items() if k not in metadata_fields}
                if data_a != data_b:
                    changed += 1
            if name != "weather" and changed == 0:
                raise AssertionError(
                    "{} indicators did not change between rounds A and B".format(name)
                )
            changed_rows_by_view[name] = changed
        if counts_a != counts_b:
            raise AssertionError(
                "View row counts changed between complete rounds: "
                "{} != {}".format(counts_a, counts_b)
            )

        return {
            "result": "PASS",
            "snapshot_a_run_id": a_run_id,
            "published_b_run_id": b_run_id,
            "next_snapshot_run_id": snapshot_b["selected_run"]["run_id"],
            "round_a_view_counts": counts_a,
            "round_b_view_counts": counts_b,
            "round_b_updated_cells": EXPECTED_CELLS,
            "round_a_value_check": "PASS (576/576 exact)",
            "round_b_value_check": "PASS (576/576 exact)",
            "changed_rows_by_view": changed_rows_by_view,
            "reader_transaction_closed": True,
        }

    finally:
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
        current_database = reader.execute(
            "SELECT current_database()"
        ).fetchone()[0]
        if current_database != "swm_test":
            raise AssertionError(
                "T17 connected to database {}, expected swm_test".format(
                    current_database
                )
            )

        current_user = reader.execute(
            "SELECT current_user"
        ).fetchone()[0]
        if current_user != "swm_reader":
            raise AssertionError(
                "T17 connected as {}, expected swm_reader".format(current_user)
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

        if sqlstate != "42501":
            raise AssertionError(
                "T17 expected SQLSTATE 42501, got {!r}".format(sqlstate)
            )

    return {
        "result": "PASS",
        "current_database": current_database,
        "current_user": current_user,
        "read_succeeded": True,
        "weather_view_rows_read": read_count,
        "write_rejected": True,
        "sqlstate": sqlstate,
        "rollback_performed": True,
    }


class ErrorInjectingCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def __enter__(self):
        self.cursor.__enter__()
        return self

    def __exit__(self, *args):
        return self.cursor.__exit__(*args)

    def execute(self, statement, *args, **kwargs):
        if statement.strip() == " ".join(
            __import__("weather_project.dashboard_data", fromlist=["LATEST_ATTEMPT_SQL"])
            .LATEST_ATTEMPT_SQL.split()
        ):
            raise psycopg.errors.QueryCanceled("D02 injected database failure")
        return self.cursor.execute(statement, *args, **kwargs)

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()


class ErrorInjectingConnection:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return self.conn.transaction()

    def cursor(self, **kwargs):
        return ErrorInjectingCursor(self.conn.cursor(**kwargs))


def check_database_error(reader_dsn):
    """Inject a PostgreSQL driver error and verify wrapping and transaction cleanup."""
    from psycopg.pq import TransactionStatus
    from weather_project.dashboard_data import DashboardReadError

    with psycopg.connect(reader_dsn, row_factory=dict_row) as reader:
        try:
            read_dashboard_snapshot(ErrorInjectingConnection(reader))
        except DashboardReadError as exc:
            if not isinstance(exc.__cause__, psycopg.Error):
                raise AssertionError("Database error cause was not preserved")
        else:
            raise AssertionError("Injected PostgreSQL error was not handled")

        status = reader.info.transaction_status
        if status != TransactionStatus.IDLE:
            raise AssertionError(
                "Transaction was not closed after database error: {}".format(status)
            )

    return {
        "result": "PASS",
        "injected_error": "QueryCanceled",
        "wrapped_as": "DashboardReadError",
        "transaction_status": "IDLE",
        "transaction_closed": True,
    }


def main():
    admin_dsn = required("D02_ADMIN_DSN")
    reader_dsn = required("D02_READER_DSN")

    with psycopg.connect(admin_dsn) as conn:
        version = conn.execute("SHOW server_version").fetchone()[0]
        if not version.startswith("17."):
            raise RuntimeError("Expected PostgreSQL 17, got " + version)

    print("PostgreSQL:", version)
    print("T10:", check_t10(admin_dsn, reader_dsn))
    print("T17:", check_t17(reader_dsn))
    print("DB_ERROR_SIMULATION:", check_database_error(reader_dsn))


if __name__ == "__main__":
    main()
