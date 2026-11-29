"""D03 tests: no API calls from the UI, D02 contract, and exact 24/48-hour windows."""
import ast
import pathlib
import sys
import unittest

import pandas as pd

APP = pathlib.Path(__file__).resolve().parents[1] / "dashboard" / "app.py"
SRC = APP.read_text(encoding="utf-8")
TREE = ast.parse(SRC)
FORBIDDEN = {"requests", "urllib", "urllib3", "http", "httpx", "aiohttp", "socket"}
D02_NAMES = {"load_dashboard_snapshot", "DashboardReadError"}  # approved D02 surface


def _load_pure(*names):
    """Exec only PERIOD_HOURS and the named plain functions (no streamlit needed)."""
    ns = {"pd": pd}
    for node in TREE.body:
        if (isinstance(node, ast.Assign) and node.targets[0].id == "PERIOD_HOURS") \
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else False:
            exec(compile(ast.Module([node], []), "app", "exec"), ns)
        if isinstance(node, ast.FunctionDef) and node.name in names:
            exec(compile(ast.Module([node], []), "app", "exec"), ns)
    return ns


def _frame(hours=48, cities=("Makkah", "Jeddah", "Riyadh", "Dammam")):
    start = pd.Timestamp("2026-11-24 00:00", tz="UTC")
    rows = [{"city_name": c, "variable_name": v, "valid_at": start + pd.Timedelta(hours=h), "value": 1.0}
            for c in cities for v in ("temperature_2m", "relative_humidity_2m") for h in range(hours)]
    return pd.DataFrame(rows)


class NoApiTest(unittest.TestCase):
    def test_no_network_imports(self):
        found = set()
        for n in ast.walk(TREE):
            if isinstance(n, ast.Import):
                found |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                found.add(n.module.split(".")[0])
        self.assertFalse(found & FORBIDDEN)
        self.assertNotIn("open-meteo", SRC.lower())


class D02ContractTest(unittest.TestCase):
    def test_imports_only_approved_d02_names(self):
        imported = set()
        for n in ast.walk(TREE):
            if isinstance(n, ast.ImportFrom) and n.module == "weather_project.dashboard_data":
                imported |= {a.name for a in n.names}
        self.assertEqual(imported, D02_NAMES)

    def test_snapshot_called_without_arguments(self):
        calls = [n for n in ast.walk(TREE) if isinstance(n, ast.Call)
                 and getattr(n.func, "id", "") == "load_dashboard_snapshot"]
        self.assertTrue(calls)
        for c in calls:
            self.assertFalse(c.args or c.keywords)

    def test_refresh_interval(self):
        self.assertIn('run_every="20s"', SRC)


class RealD02Test(unittest.TestCase):
    """Runs only when the approved D02 package is importable (PYTHONPATH=src)."""

    def test_names_and_signature_match_approved_d02(self):
        import inspect
        try:
            from weather_project import dashboard_data as d02
        except ModuleNotFoundError:
            self.skipTest("weather_project (D02) not on PYTHONPATH")
        self.assertEqual(len(inspect.signature(d02.load_dashboard_snapshot).parameters), 0)
        self.assertTrue(issubclass(d02.DashboardReadError, Exception))
        for name in D02_NAMES:
            self.assertTrue(hasattr(d02, name))
        self.assertFalse(hasattr(d02, "load_latest_published_run_id"))

    def test_view_columns_used_by_app_exist_in_d02_sql(self):
        import re
        try:
            from weather_project import dashboard_data as d02
        except ModuleNotFoundError:
            self.skipTest("weather_project (D02) not on PYTHONPATH")
        self.assertIn("v_weather_enriched", d02.VIEW_QUERIES["weather"])
        for col in ("city_name", "variable_name", "valid_at", "value"):
            self.assertIn(f'"{col}"', SRC)  # columns the app reads from snapshot["weather"]


class PeriodWindowTest(unittest.TestCase):
    def setUp(self):
        self.apply = _load_pure("apply_period")["apply_period"]
        self.df = _frame()
        self.latest = self.df["valid_at"].max()

    def counts(self, period):
        out = self.apply(self.df, self.latest, period)
        return out.groupby(["city_name", "variable_name"]).size()

    def test_24_hours_is_24_readings_per_series(self):
        c = self.counts("24 hours")
        self.assertEqual(len(c), 8)
        self.assertTrue((c == 24).all(), c.to_dict())

    def test_48_hours_is_48_readings_per_series(self):
        self.assertTrue((self.counts("48 hours") == 48).all())

    def test_all_available_unchanged(self):
        self.assertEqual(len(self.apply(self.df, self.latest, "All available data")), len(self.df))

    def test_window_uses_run_end_even_if_city_misses_last_hour(self):
        df = self.df[~((self.df.city_name == "Dammam") & (self.df.valid_at == self.latest))]
        out = self.apply(df, self.latest, "24 hours")
        self.assertEqual(out[out.city_name == "Dammam"].groupby("variable_name").size().max(), 23)
        self.assertEqual(out[out.city_name == "Makkah"].groupby("variable_name").size().max(), 24)


class TestModeOptInTest(unittest.TestCase):
    """Test mode is an explicit opt-in; the normal path stays on D02's loader."""

    def test_test_mode_needs_explicit_env_flag(self):
        self.assertIn('os.getenv("D03_TEST_MODE") == "1"', SRC)

    def test_test_source_is_never_imported_at_module_level(self):
        top = [n for n in TREE.body if isinstance(n, ast.ImportFrom) and n.module == "d03_test_source"]
        self.assertFalse(top)

    def test_normal_path_still_calls_d02_loader_once(self):
        calls = [n for n in ast.walk(TREE) if isinstance(n, ast.Call)
                 and getattr(n.func, "id", "") == "load_dashboard_snapshot"]
        self.assertEqual(len(calls), 1)


class TestSourceGuardTest(unittest.TestCase):
    """d03_test_source must refuse anything but swm_test / swm_reader and point at test runs only."""

    def setUp(self):
        sys.path.insert(0, str(APP.parent))
        try:
            import d03_test_source as src
        except ModuleNotFoundError:
            self.skipTest("weather_project (D02) not on PYTHONPATH")
        self.src = src

    def _conn(self, db, user):
        class Cur:
            def fetchone(self_inner):
                return {"db": db, "usr": user}

        class Conn:
            rolled_back = False

            def execute(self_inner, *_):
                return Cur()

            def rollback(self_inner):
                self_inner.rolled_back = True
        return Conn()

    def test_accepts_swm_test_as_swm_reader_and_ends_implicit_transaction(self):
        conn = self._conn("swm_test", "swm_reader")
        self.assertEqual(self.src.check_identity(conn), ("swm_test", "swm_reader"))
        self.assertTrue(conn.rolled_back)

    def test_rejects_other_database_or_user(self):
        for db, user in (("swm", "swm_reader"), ("swm_test", "swm_admin")):
            with self.assertRaises(Exception):
                self.src.check_identity(self._conn(db, user))

    def test_queries_point_only_at_test_runs_and_test_views(self):
        from weather_project import dashboard_data as d02
        t = self.src.TEST_QUERIES
        for stmt in (d02.LATEST_PUBLISHED_SQL, d02.LATEST_ATTEMPT_SQL):
            self.assertIn("is_test = TRUE", t[stmt])
            self.assertNotIn("is_test = FALSE", t[stmt])
        for stmt in d02.VIEW_QUERIES.values():
            self.assertIn("d02_test_views.", t[stmt])
            self.assertNotIn("public.", t[stmt])


SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"


def _point(run_id, counter=4, attempts=0, monitor_ok=True):
    return {"run_id": run_id, "counter": counter, "attempts": attempts, "other_attempts": 0, "monitor_ok": monitor_ok}


class VerifyRefreshDecisionTest(unittest.TestCase):
    """verify_d03_refresh.evaluate(): the writer's record is mandatory and no counter may move."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import verify_d03_refresh as v
        self.v = v
        self.state = {"a_run_id": 20, "b_run_id": 21}
        self.record = {"a_run_id": 20, "b_run_id": 21, "completed_epoch": 1.0}

    def run_eval(self, before=None, published=None, after=None, record="default", state="default", elapsed=25.0):
        return self.v.evaluate(
            before or _point(20), published or _point(21), after or _point(21),
            self.record if record == "default" else record,
            self.state if state == "default" else state, elapsed)

    def test_happy_path_passes(self):
        ok, reasons = self.run_eval()
        self.assertTrue(ok, reasons)

    def test_missing_publish_record_is_fail_not_discovery_time(self):
        ok, reasons = self.run_eval(record=None, elapsed=None)
        self.assertFalse(ok)
        self.assertTrue(any("publish record" in r for r in reasons))

    def test_wait_for_writer_record_returns_none_for_missing_or_foreign_record(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "d03_published_b.json"
            self.assertIsNone(self.v.wait_for_writer_record(21, wait=0, path=path))
            path.write_text('{"a_run_id": 20, "b_run_id": 99, "completed_epoch": 1}')  # another run's record
            self.assertIsNone(self.v.wait_for_writer_record(21, wait=0, path=path))
            path.write_text('{"a_run_id": 20, "b_run_id": 21, "completed_epoch": 1}')
            self.assertEqual(self.v.wait_for_writer_record(21, wait=0, path=path)["b_run_id"], 21)

    def test_mismatching_run_ids_fail(self):
        ok, _ = self.run_eval(record={**self.record, "a_run_id": 7})
        self.assertFalse(ok)
        ok, _ = self.run_eval(record={**self.record, "b_run_id": 22})
        self.assertFalse(ok)
        ok, _ = self.run_eval(before=_point(19))
        self.assertFalse(ok)
        ok, _ = self.run_eval(after=_point(22))
        self.assertFalse(ok)

    def test_fixture_counter_increase_in_any_phase_fails(self):
        for which in ("before", "published", "after"):
            points = {"before": _point(20), "published": _point(21), "after": _point(21)}
            points[which] = {**points[which], "counter": 5}
            ok, reasons = self.run_eval(**points)
            self.assertFalse(ok, which)
            self.assertTrue(any("fixture counter" in r for r in reasons), which)

    def test_observed_attempt_increase_in_any_phase_fails(self):
        for which in ("before", "published", "after"):
            points = {"before": _point(20), "published": _point(21), "after": _point(21)}
            points[which] = {**points[which], "attempts": 1}
            ok, _ = self.run_eval(**points)
            self.assertFalse(ok, which)

    def test_monitor_not_live_fails(self):
        ok, _ = self.run_eval(after=_point(21, monitor_ok=False))
        self.assertFalse(ok)

    def test_more_than_30_seconds_fails(self):
        ok, _ = self.run_eval(elapsed=31.0)
        self.assertFalse(ok)


class NetMonitorTest(unittest.TestCase):
    """The monitor logs and refuses weather-service connections; local traffic is untouched."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import d03_net_monitor as net
        self.net = net

    def test_host_classes(self):
        k = self.net.host_kind
        self.assertEqual(k("api.open-meteo.com"), "weather")
        self.assertEqual(k("geocoding-api.open-meteo.com"), "weather")
        self.assertEqual(k("open-meteo.com.evil.example"), "other")
        self.assertEqual(k("127.0.0.1"), "local")
        self.assertEqual(k("localhost"), "local")
        self.assertEqual(k("::1"), "local")
        self.assertEqual(k("db.internal", allowed=("db.internal",)), "local")
        self.assertEqual(k("example.org"), "other")

    def test_log_counts_attempts_but_not_probe_and_requires_start_and_probe(self):
        import socket
        import tempfile
        orig = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex
        with tempfile.TemporaryDirectory() as d:
            log = pathlib.Path(d) / "net.log"
            m = self.net.Monitor(log)
            try:
                self.assertFalse(self.net.summarize(log)["started"])
                m.reset()
                m.install()
                m.probe()
                s = self.net.summarize(log)
                self.assertTrue(s["started"] and s["probe_seen"])
                self.assertEqual((s["weather"], s["other"]), (0, 0))  # probe is not counted

                with self.assertRaises(OSError):
                    socket.getaddrinfo("api.open-meteo.com", 443)
                sock = socket.socket()
                self.assertNotEqual(sock.connect_ex(("api.open-meteo.com", 443)), 0)
                with self.assertRaises(ConnectionRefusedError):
                    sock.connect(("203.0.113.9", 443))
                sock.close()
                s = self.net.summarize(log)
                self.assertEqual((s["weather"], s["other"]), (2, 1))

                socket.getaddrinfo("localhost", 80)  # local traffic: not logged
                self.assertEqual(self.net.summarize(log)["weather"], 2)
            finally:
                socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex = orig


class CleanupGuardTest(unittest.TestCase):
    """d03_fixture.cleanup() deletes only what the recorded experiment created; no state, no delete."""

    GOOD = {"a_run_id": 20, "b_run_id": 21, "reference_hour": "2026-11-29T00:00:00+00:00",
            "database": "swm_test", "created_views_schema": True}
    HOUR = __import__("datetime").datetime(2026, 11, 29, tzinfo=__import__("datetime").timezone.utc)

    def setUp(self):
        import tempfile
        from unittest import mock
        sys.path.insert(0, str(SCRIPTS))
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        try:
            import d03_fixture as fx
        except ModuleNotFoundError:
            self.skipTest("psycopg / weather_project (D02) not importable (use PYTHONPATH=src)")
        self.fx = fx
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        self.state_path, self.published_path = root / "state.json", root / "published.json"
        self.executed = []
        self.connected = []
        for patcher in (
            mock.patch.object(fx, "STATE", self.state_path),
            mock.patch.object(fx, "PUBLISHED", self.published_path),
            mock.patch.object(fx.t10, "required", lambda name: "dsn-not-used"),
            mock.patch.object(fx.t10, "require_test_database", lambda conn, who: self.counts["database"]),
            mock.patch.object(fx.psycopg, "connect", self.fake_connect),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.counts = {"cells": fx.t10.EXPECTED_CELLS, "foreign": 0, "shared": 0, "cities": len(fx.CITY_IDS),
                       "runs": [(20, "forecast", True, self.HOUR), (21, "forecast", True, self.HOUR)],
                       "schema": True, "database": "swm_test"}

    def state(self, **over):
        state = {**self.GOOD, "created_city_ids": list(self.fx.CITY_IDS), **over}
        self.state_path.write_text(__import__("json").dumps(state))
        self.published_path.write_text("{}")
        return state

    def fake_connect(self, dsn):
        self.connected.append(dsn)
        test = self

        class Result:
            def __init__(self, rows):
                self.rows = rows

            def fetchone(self):
                return self.rows[0] if self.rows else None

            def fetchall(self):
                return self.rows

        class Conn:
            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *exc):
                return False

            def execute(self_inner, sql, params=None):
                test.executed.append(" ".join(sql.split()))
                c = test.counts
                if "FROM public.ingestion_runs WHERE run_id" in sql:
                    return Result(c["runs"])
                if "information_schema.schemata" in sql:
                    return Result([(1,)] if c["schema"] else [])
                if "NOT (first_seen_run_id" in sql:
                    return Result([(c["foreign"],)])
                if "NOT (city_id" in sql:
                    return Result([(c["shared"],)])
                if "first_seen_run_id = ANY" in sql and sql.startswith("SELECT"):
                    return Result([(c["cells"],)])
                if "FROM public.cities" in sql:
                    return Result([(c["cities"],)])
                return Result([])

        return Conn()

    def writes(self):
        return [q for q in self.executed if q.startswith(("DELETE", "DROP", "UPDATE", "INSERT"))]

    def test_missing_state_runs_no_delete_and_does_not_even_connect(self):
        with self.assertRaises(SystemExit):
            self.fx.cleanup()
        self.assertEqual(self.connected, [])
        self.assertEqual(self.executed, [])

    def test_incomplete_state_runs_no_delete(self):
        for bad in ({"a_run_id": None}, {"created_views_schema": "yes"}, {"created_city_ids": [1, 2]}):
            self.state(**bad)
            with self.assertRaises(SystemExit):
                self.fx.cleanup()
        self.assertEqual(self.writes(), [])

    def test_unreadable_state_runs_no_delete(self):
        self.state_path.write_text("{not json")
        with self.assertRaises(SystemExit):
            self.fx.cleanup()
        self.assertEqual(self.connected, [])

    def test_database_not_matching_state_runs_no_delete(self):
        mismatches = ({"cells": 100}, {"foreign": 3}, {"shared": 1}, {"cities": 3}, {"schema": False},
                      {"runs": [(20, "forecast", True, self.HOUR)]},
                      {"runs": [(20, "forecast", True, self.HOUR), (21, "forecast", False, self.HOUR)]})
        for change in mismatches:
            self.counts.update({"cells": self.fx.t10.EXPECTED_CELLS, "foreign": 0, "shared": 0,
                                "cities": len(self.fx.CITY_IDS), "schema": True,
                                "database": "swm_test",
                                "runs": [(20, "forecast", True, self.HOUR), (21, "forecast", True, self.HOUR)]})
            self.counts.update(change)
            self.state()
            with self.assertRaises(SystemExit, msg=str(change)):
                self.fx.cleanup()
        self.assertEqual(self.writes(), [])
        self.assertTrue(self.state_path.exists())  # state kept so nothing is lost

    def test_database_name_differs_from_state_runs_no_delete(self):
        """State written for another database than the one cleanup is connected to."""
        self.state(database="swm_other")
        with self.assertRaises(SystemExit):
            self.fx.cleanup()
        self.assertEqual(self.writes(), [])
        self.counts["database"] = "swm_other"  # connection itself reports a different database
        self.state()
        with self.assertRaises(SystemExit):
            self.fx.cleanup()
        self.assertEqual(self.writes(), [])
        self.assertTrue(self.state_path.exists())

    def test_reference_hour_differs_from_state_runs_no_delete(self):
        """Runs in the database have another reference hour than the one seed-a recorded."""
        import datetime as dt
        other = dt.datetime(2026, 11, 29, 1, tzinfo=dt.timezone.utc)
        for runs in ([(20, "forecast", True, other), (21, "forecast", True, self.HOUR)],
                     [(20, "forecast", True, self.HOUR), (21, "forecast", True, other)]):
            self.counts["runs"] = runs
            self.state()
            with self.assertRaises(SystemExit):
                self.fx.cleanup()
        self.counts["runs"] = [(20, "forecast", True, self.HOUR), (21, "forecast", True, self.HOUR)]
        self.state(reference_hour="2026-11-29T05:00:00+00:00")  # state says another hour than the runs
        with self.assertRaises(SystemExit):
            self.fx.cleanup()
        self.assertEqual(self.writes(), [])
        self.assertTrue(self.state_path.exists())

    def test_state_without_database_or_reference_hour_runs_no_delete(self):
        for missing in ("database", "reference_hour"):
            state = {**self.GOOD, "created_city_ids": list(self.fx.CITY_IDS)}
            del state[missing]
            self.state_path.write_text(__import__("json").dumps(state))
            with self.assertRaises(SystemExit):
                self.fx.cleanup()
        self.state(reference_hour="not-a-time")
        with self.assertRaises(SystemExit):
            self.fx.cleanup()
        self.assertEqual(self.connected, [])
        self.assertEqual(self.writes(), [])

    def test_matching_state_deletes_only_recorded_rows(self):
        self.state()
        self.fx.cleanup()
        writes = self.writes()
        self.assertEqual(len(writes), 4)
        self.assertIn("first_seen_run_id = ANY", writes[0])  # weather rows tied to the run ids, not just cities
        self.assertIn("run_id = ANY", writes[1])
        self.assertTrue(writes[2].startswith("DELETE FROM public.cities"))
        self.assertTrue(writes[3].startswith("DROP SCHEMA"))
        self.assertFalse(self.state_path.exists() or self.published_path.exists())

    def test_schema_not_dropped_when_experiment_did_not_create_it(self):
        self.state(created_views_schema=False)
        self.fx.cleanup()
        self.assertFalse([q for q in self.writes() if q.startswith("DROP")])


if __name__ == "__main__":
    unittest.main()
