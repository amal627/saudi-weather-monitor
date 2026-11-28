"""D02 unit tests for the consistent read-only dashboard snapshot."""

import importlib.util
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from weather_project import dashboard_data


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, statement):
        self.conn.statements.append(" ".join(statement.split()))
        if self.conn.fail_on == statement:
            raise self.conn.error
        if statement == dashboard_data.LATEST_PUBLISHED_SQL:
            self.rows = [self.conn.run] if self.conn.run else []
        elif statement == dashboard_data.LATEST_ATTEMPT_SQL:
            self.rows = [self.conn.attempt] if self.conn.attempt else []
        elif statement.startswith("SELECT * FROM public."):
            view = statement.split("public.", 1)[1].split()[0]
            self.rows = self.conn.views[view]
        else:
            self.rows = []

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class FakeConnection:
    def __init__(self, run=None, attempt=None, views=None):
        self.run = run
        self.attempt = attempt
        self.views = views or {
            "v_weather_enriched": [],
            "v_hourly_analytics": [],
            "v_city_summary": [],
            "v_daily_analytics": [],
        }
        self.statements = []
        self.transaction_closed = False
        self.transaction_outcome = None
        self.fail_on = None
        self.error = None

    @contextmanager
    def transaction(self):
        try:
            yield
        except BaseException:
            self.transaction_outcome = "rollback"
            raise
        else:
            self.transaction_outcome = "commit"
        finally:
            self.transaction_closed = True

    def cursor(self, **_):
        return FakeCursor(self)


def test_reads_one_read_only_repeatable_read_snapshot():
    run = {"run_id": 17, "status": "published"}
    conn = FakeConnection(run=run)

    result = dashboard_data.read_dashboard_snapshot(conn)

    assert result["selected_run"] == run
    assert "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY" in conn.statements
    assert len([s for s in conn.statements if s.startswith("SELECT * FROM public.")]) == 4
    assert conn.transaction_closed is True


def test_no_published_run_returns_empty_datasets_but_keeps_latest_attempt():
    attempt = {"run_id": 18, "status": "failed"}
    conn = FakeConnection(run=None, attempt=attempt)

    result = dashboard_data.read_dashboard_snapshot(conn)

    assert result["selected_run"] is None
    assert result["latest_attempt"] == attempt
    assert all(result[name] == [] for name in dashboard_data.VIEW_QUERIES)
    assert not any(s.startswith("SELECT * FROM public.") for s in conn.statements)


def test_rejects_rows_that_do_not_match_selected_run():
    conn = FakeConnection(
        run={"run_id": 17, "status": "published"},
        views={
            "v_weather_enriched": [{"run_id": 16}],
            "v_hourly_analytics": [],
            "v_city_summary": [],
            "v_daily_analytics": [],
        },
    )

    with pytest.raises(dashboard_data.DashboardReadError, match="another run"):
        dashboard_data.read_dashboard_snapshot(conn)
    assert conn.transaction_closed is True


def test_failed_latest_attempt_does_not_replace_last_published_run():
    published = {"run_id": 17, "status": "published"}
    failed = {"run_id": 18, "status": "failed"}
    conn = FakeConnection(run=published, attempt=failed)

    result = dashboard_data.read_dashboard_snapshot(conn)

    assert result["selected_run"] == published
    assert result["latest_attempt"] == failed


class SimulatedPostgresError(Exception):
    """Stands in for psycopg.Error, so this test needs no database."""


@pytest.mark.parametrize(
    "failing_sql",
    [
        dashboard_data.LATEST_PUBLISHED_SQL,
        dashboard_data.LATEST_ATTEMPT_SQL,
        dashboard_data.VIEW_QUERIES["hourly"],
    ],
    ids=["published_run_query", "latest_attempt_query", "view_query"],
)
def test_postgres_error_is_wrapped_and_transaction_is_closed(
    monkeypatch, failing_sql
):
    monkeypatch.setattr(
        dashboard_data, "psycopg", SimpleNamespace(Error=SimulatedPostgresError)
    )
    conn = FakeConnection(run={"run_id": 17, "status": "published"})
    conn.fail_on = failing_sql
    conn.error = SimulatedPostgresError("simulated PostgreSQL failure")

    with pytest.raises(
        dashboard_data.DashboardReadError, match="consistent dashboard snapshot"
    ) as caught:
        dashboard_data.read_dashboard_snapshot(conn)

    assert caught.value.__cause__ is conn.error
    assert conn.transaction_outcome == "rollback"
    assert conn.transaction_closed is True
    # Nothing else is executed after the failing statement.
    assert conn.statements[-1] == " ".join(failing_sql.split())


def run_t17_with_fake_reader(monkeypatch, database, has_insert, error, match):
    """Run check_t17 against a fake reader and require a stop before INSERT."""
    pytest.importorskip("psycopg")
    spec = importlib.util.spec_from_file_location(
        "verify_d02_postgres",
        Path(__file__).with_name("verify_d02_postgres.py"),
    )
    verify = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verify)
    statements = []

    class FakeReader:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, statement):
            statements.append(statement)
            if "has_table_privilege" in statement:
                value = has_insert
            elif "current_database" in statement:
                value = database
            else:
                value = "swm_reader"
            return SimpleNamespace(fetchone=lambda: (value,))

    monkeypatch.setattr(verify.psycopg, "connect", lambda *a, **k: FakeReader())

    with pytest.raises(error, match=match):
        verify.check_t17("unused-dsn")

    assert not any("INSERT INTO" in statement for statement in statements)


def test_t17_refuses_wrong_database_before_insert(monkeypatch):
    run_t17_with_fake_reader(
        monkeypatch, "swm", False, RuntimeError, "must be connected to swm_test"
    )


def test_t17_fails_when_reader_has_insert_privilege(monkeypatch):
    run_t17_with_fake_reader(
        monkeypatch, "swm_test", True, AssertionError, "has INSERT privilege"
    )


def test_dashboard_reads_newly_published_run_on_next_snapshot():
    conn = FakeConnection(
        run={"run_id": 17, "status": "published"}
    )

    first_snapshot = dashboard_data.read_dashboard_snapshot(conn)
    assert first_snapshot["selected_run"]["run_id"] == 17

    conn.run = {"run_id": 18, "status": "published"}

    second_snapshot = dashboard_data.read_dashboard_snapshot(conn)
    assert second_snapshot["selected_run"]["run_id"] == 18
