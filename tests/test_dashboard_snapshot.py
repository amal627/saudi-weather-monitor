"""D02 unit tests for the consistent read-only dashboard snapshot."""

from contextlib import contextmanager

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

    @contextmanager
    def transaction(self):
        try:
            yield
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


def test_postgres_error_is_wrapped_and_transaction_is_closed(monkeypatch):
    psycopg = pytest.importorskip("psycopg")

    class FailingCursor(FakeCursor):
        def execute(self, statement):
            if statement == dashboard_data.LATEST_ATTEMPT_SQL:
                raise psycopg.errors.QueryCanceled("simulated PostgreSQL failure")
            return super().execute(statement)

    class FailingConnection(FakeConnection):
        def cursor(self, **_):
            return FailingCursor(self)

    conn = FailingConnection(run={"run_id": 17, "status": "published"})
    with pytest.raises(dashboard_data.DashboardReadError, match="Unable to read"):
        dashboard_data.read_dashboard_snapshot(conn)

    assert conn.transaction_closed is True
