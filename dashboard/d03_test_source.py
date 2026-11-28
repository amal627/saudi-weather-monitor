"""D03 test mode: read the synthetic is_test = TRUE runs instead of real ones.

Used ONLY when the dashboard is started with D03_TEST_MODE=1 and by
scripts/verify_d03_refresh.py, so both see exactly the same test runs.
The normal dashboard path (load_dashboard_snapshot) is untouched and keeps
excluding synthetic runs.

Same idea as FixtureSourceConnection in tests/verify_d02_postgres.py (T10):
D02's own queries are re-pointed at the test runs and at the temporary
d02_test_views schema; read_dashboard_snapshot() itself is not modified.
"""

from weather_project.dashboard_data import (
    LATEST_ATTEMPT_SQL,
    LATEST_PUBLISHED_SQL,
    VIEW_QUERIES,
    DashboardReadError,
    dashboard_connection,
    read_dashboard_snapshot,
)

TEST_DATABASE = "swm_test"
TEST_READER = "swm_reader"
TEST_SCHEMA = "d02_test_views"
REAL_FILTER = "is_test = FALSE"
TEST_FILTER = "is_test = TRUE"


def _to_test_sql(statement):
    assert statement.count(REAL_FILTER) == 1, "Unexpected is_test filter"
    return statement.replace(REAL_FILTER, TEST_FILTER)


TEST_QUERIES = {
    LATEST_PUBLISHED_SQL: _to_test_sql(LATEST_PUBLISHED_SQL),
    LATEST_ATTEMPT_SQL: _to_test_sql(LATEST_ATTEMPT_SQL),
}
TEST_QUERIES.update(
    {
        statement: statement.replace("public.", TEST_SCHEMA + ".")
        for statement in VIEW_QUERIES.values()
    }
)


class _TestCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def __enter__(self):
        self.cursor.__enter__()
        return self

    def __exit__(self, *args):
        return self.cursor.__exit__(*args)

    def execute(self, statement, *args, **kwargs):
        return self.cursor.execute(TEST_QUERIES.get(statement, statement), *args, **kwargs)

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()


class _TestConnection:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return self.conn.transaction()

    def cursor(self, **kwargs):
        return _TestCursor(self.conn.cursor(**kwargs))


def check_identity(conn):
    """Refuse anything except swm_test as swm_reader; return (database, user).

    The check runs on the reader connection itself, before any test view is
    used. rollback() closes the implicit transaction so the snapshot that
    follows can still start with SET TRANSACTION ISOLATION LEVEL.
    """
    row = conn.execute(
        "SELECT current_database() AS db, current_user AS usr"
    ).fetchone()
    conn.rollback()
    if row["db"] != TEST_DATABASE or row["usr"] != TEST_READER:
        raise DashboardReadError(
            "Test mode requires {}/{}, got {}/{}".format(
                TEST_DATABASE, TEST_READER, row["db"], row["usr"]
            )
        )
    return row["db"], row["usr"]


def load_test_snapshot():
    """Same shape as load_dashboard_snapshot(), plus a 'test_mode' marker."""
    try:
        with dashboard_connection() as conn:
            database, user = check_identity(conn)
            snapshot = read_dashboard_snapshot(_TestConnection(conn))
    except DashboardReadError:
        raise
    except Exception as exc:
        if type(exc).__module__.startswith("psycopg"):
            raise DashboardReadError("Unable to read the test snapshot") from exc
        raise
    snapshot["test_mode"] = {"database": database, "user": user}
    return snapshot
