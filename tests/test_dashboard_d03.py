"""D03 tests: no API calls from the UI, D02 contract, and exact 24/48-hour windows."""
import ast
import pathlib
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


if __name__ == "__main__":
    unittest.main()
