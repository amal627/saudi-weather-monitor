"""D05 tests: T14 (trace exact and recomputable) and T18 (test/production/path isolation).

No live DB and no network. Run like D02:  PYTHONPATH=src python -m pytest -v tests/test_dashboard_quality.py
Forecast payloads here are synthetic test fixtures (is_test), not source evidence.
"""
import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from weather_project import dashboard_data, dashboard_quality
from weather_project.artifacts_access import ArtifactAccessError, ArtifactsRoot, redact, resolve_json_pointer, sanitize_text
from weather_project.dashboard_checks import (attempts_report, quarantine_report, run_consistency, trace_moving_avg,
                                              trace_view_cell)

REF = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)
RUN_ID, GEO_RUN = 8, 1


def _write(root: Path, rel: str, data: bytes) -> str:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def fx(tmp_path):
    root = tmp_path / "artifacts" / "test"
    root.mkdir(parents=True)
    temps = [30.0 + i * 0.5 for i in range(48)]
    rh = [20 + (i % 10) for i in range(48)]
    rh[7] = 150  # injected test fault
    payload = {"latitude": 24.6875, "longitude": 46.75,
               "hourly_units": {"time": "unixtime", "temperature_2m": "°C", "relative_humidity_2m": "%"},
               "hourly": {"time": [int((REF + timedelta(hours=i)).timestamp()) for i in range(48)],
                          "temperature_2m": temps, "relative_humidity_2m": rh}}
    # Real archive layout (src/weather_project/archive.py): request.json + response-meta.json (+ response.bin)
    base = f"raw/source=forecast/city=108410/date=2026-11-24/run_id={RUN_ID}"
    params = {"latitude": 24.68773, "longitude": 46.72185,
              "hourly": "temperature_2m,relative_humidity_2m,apparent_temperature",
              "start_hour": "2026-11-24T09:00", "end_hour": "2026-11-26T08:00", "timezone": "GMT",
              "timeformat": "unixtime", "api_key": "must-not-leak"}

    def request(attempt):
        return json.dumps({"method": "GET", "source": "forecast", "city": "108410", "run_id": str(RUN_ID),
                           "attempt": attempt, "is_test": True, "finished_at_utc": "2026-11-24T09:00:05+00:00",
                           "url": "https://api.open-meteo.com/v1/forecast", "params": params}).encode()

    # attempt 1 failed (timeout): no body, raw_path null, error_type kept
    failed_meta = f"{base}/attempt=1/response-meta.json"
    _write(root, f"{base}/attempt=1/request.json", request(1))
    _write(root, failed_meta, json.dumps({
        "response_status": None, "retrieved_at_utc": None, "raw_path": None, "raw_sha256": None,
        "error_type": "timeout after connect to db password=FAKE_VALUE_5"}).encode())
    # attempt 2 succeeded
    d = f"{base}/attempt=2"
    raw_path = f"{d}/response.bin"
    raw_sha = _write(root, raw_path, json.dumps(payload).encode())
    _write(root, f"{d}/request.json", request(2))
    meta_path = f"{d}/response-meta.json"
    _write(root, meta_path, json.dumps({
        "response_status": 200, "retrieved_at_utc": "2026-11-24T09:00:05+00:00",
        "raw_path": raw_path, "raw_sha256": raw_sha, "error_type": None}).encode())
    selected = {"id": 108410, "name": "Riyadh", "country_code": "SA", "feature_code": "PPLC", "admin1": "Riyadh Region",
                "timezone": "Asia/Riyadh", "latitude": 24.68773, "longitude": 46.72185}
    geo = {"results": [{"id": 400679, "name": "King Khalid Airport", "feature_code": "AIRP", "country_code": "SA"}, selected]}
    geo_path = f"raw/source=geocoding/city=riyadh/date=2026-11-23/run_id={GEO_RUN}/attempt=1/response.bin"
    city = {"city_id": 108410, "name": "Riyadh", "country_code": "SA", "feature_code": "PPLC", "admin_region": "Riyadh Region",
            "timezone": "Asia/Riyadh", "latitude": 24.68773, "longitude": 46.72185, "source_record": selected,
            "geo_run_id": GEO_RUN, "geo_retrieved_at": REF - timedelta(days=1), "geo_raw_path": geo_path,
            "geo_raw_sha256": _write(root, geo_path, json.dumps(geo).encode())}

    def cell(var_id, key, unit, i, v):
        return {"city_id": 108410, "variable_id": var_id, "source_key": key, "unit": unit,
                "valid_at": REF + timedelta(hours=i), "value": float(v), "retrieved_at": REF,
                "first_seen_run_id": RUN_ID, "last_seen_run_id": RUN_ID, "last_changed_run_id": RUN_ID,
                "raw_path": raw_path, "raw_sha256": raw_sha, "json_pointer": f"/hourly/{key}/{i}"}

    cells = [cell(1, "temperature_2m", "°C", i, temps[i]) for i in range(48)]
    cells += [cell(2, "relative_humidity_2m", "%", i, rh[i]) for i in range(48) if i != 7]
    rec = {"run_id": RUN_ID, "is_test": True, "city_id": 108410, "variable_id": 2,
           "valid_at_utc": "2026-11-24T16:00:00Z", "raw_value": 150, "error_code": "humidity_out_of_range",
           "error_message": "expected 0 <= value <= 100", "raw_path": raw_path, "raw_sha256": raw_sha,
           "json_pointer": "/hourly/relative_humidity_2m/7"}
    _write(root, f"quarantine/date=2026-11-24/run_id={RUN_ID}/rejected.jsonl", (json.dumps(rec) + "\n").encode())
    n = len(cells)
    run = {"run_id": RUN_ID, "kind": "forecast", "is_test": True, "status": "published_with_quarantine",
           "reference_hour": REF, "started_at": REF, "finished_at": REF, "published_at": REF,
           "code_revision": "594c0b3", "config_hash": "f" * 64,
           "manifest": {"run_id": RUN_ID, "kind": "forecast", "is_test": True, "request_count": 2,
                        "cities": [{"city_id": 108410, "city_name": "Riyadh", "expected_cells": n + 1,
                                    "accepted_cells": n, "rejected_cells": 1,
                                    "attempt_metadata_paths": [failed_meta, meta_path], "metadata_path": meta_path,
                                    "raw_path": raw_path, "raw_sha256": raw_sha,
                                    "retrieved_at_utc": "2026-11-24T09:00:05+00:00",
                                    "requested_coordinates": {"latitude": 24.68773, "longitude": 46.72185},
                                    "returned_coordinates": {"latitude": 24.6875, "longitude": 46.75}}],
                        "quarantine": [dict(rec, run_id=str(RUN_ID))]},
           "expected_cells": n + 1, "accepted_cells": n, "rejected_cells": 1,
           "inserted_cells": n, "changed_cells": 0, "unchanged_cells": 0}
    hourly = {}
    for i in range(48):
        t = int((REF + timedelta(hours=i)).timestamp())
        hourly[(108410, 1, t)] = {"moving_avg_3h": sum(temps[i - 2:i + 1]) / 3 if i >= 2 else None,
                                  "moving_avg_coverage": min(i + 1, 3)}
    enriched = {(c["city_id"], c["variable_id"], int(c["valid_at"].timestamp())):
                dict(c, run_id=RUN_ID) for c in cells}
    lineage = {"views": {"v_weather_enriched": {"columns": {"value": {"source": "weather_values.value"}}},
                         "v_hourly_analytics": {"columns": {"moving_avg_3h": {"transformation": "AVG t-2h..t"}}}},
               "columns": {"weather_values.value": {"source": "/hourly/{source_key}/{index}"}}}
    geo_runs = {GEO_RUN: {"run_id": GEO_RUN, "kind": "bootstrap", "status": "published", "is_test": True,
                          "published_at": REF - timedelta(days=1),
                          "manifest": {"run_id": GEO_RUN, "kind": "bootstrap", "cities": [
                              {"city_id": 108410, "raw_path": geo_path, "raw_sha256": city["geo_raw_sha256"],
                               "selected_json_pointer": "/results/1"}]}}}
    snap = {"db_name": "swm_test", "run": run, "cells": cells, "cities": {108410: city}, "geo_runs": geo_runs,
            "hourly": hourly,
            "enriched": enriched, "b07_module": True, "lineage": lineage,
            "view_sql": {"v_weather_enriched": "SELECT ...", "v_hourly_analytics": "SELECT ..."}}
    art = ArtifactsRoot.create(root, "test")
    return {"root": root, "tmp": tmp_path, "raw_path": raw_path, "snap": snap, "art": art, "d": d,
            "attempts": attempts_report(snap, art)}


def failed(result):
    return [c["check"] for c in result["checks"] if c["ok"] is False]


# ---------------------------------------------------------------- T18
def blocked(art, path, code):
    with pytest.raises(ArtifactAccessError) as caught:
        art.read_bytes(path)
    assert caught.value.code == code


def test_t18_traversal_absolute_backslash_and_symlink_rejected(fx):
    (fx["tmp"] / ".env.db").write_text("POSTGRES_PASSWORD=FAKE_VALUE_3")
    art = fx["art"]
    blocked(art, "raw/../../../.env.db", "traversal")
    blocked(art, str(fx["tmp"] / ".env.db"), "absolute_path")
    blocked(art, "raw\\..\\x", "bad_characters")
    os.symlink(fx["tmp"] / ".env.db", fx["root"] / "raw" / "link.env")
    blocked(art, "raw/link.env", "outside_root")


def test_t18_production_root_cannot_reach_test_subtree(fx):
    prod = ArtifactsRoot.create(fx["root"].parent, "production")
    blocked(prod, "test/" + fx["raw_path"], "mode_mismatch")
    (fx["root"].parent / "raw").mkdir()
    os.symlink(fx["root"] / fx["raw_path"], fx["root"].parent / "raw" / "sneaky.bin")
    blocked(prod, "raw/sneaky.bin", "mode_mismatch")


def test_t18_mode_and_root_must_agree(fx):
    with pytest.raises(ArtifactAccessError):
        ArtifactsRoot.create(fx["root"], "production")      # production on .../test
    with pytest.raises(ArtifactAccessError):
        ArtifactsRoot.create(fx["root"].parent, "test")     # test on production root
    with pytest.raises(dashboard_quality.ModeGuardError):
        dashboard_quality.check_mode("production", "swm_test")
    with pytest.raises(dashboard_quality.ModeGuardError):
        dashboard_quality.check_mode("test", "swm")


def test_redaction_and_pointer_escapes():
    assert redact({"params": {"api_key": "s", "x": 1}})["params"] == {"api_key": "***redacted***", "x": 1}
    msg = sanitize_text("connect failed password=FAKE_VALUE_1 dsn postgresql://swm_reader:FAKE_VALUE_2@db/swm at /Users/alaa/x")
    assert "FAKE_VALUE_1" not in msg and "FAKE_VALUE_2" not in msg and "/Users/alaa" not in msg
    assert "FAKE_VALUE_1" not in json.dumps(redact({"error_details": {"msg": "PGPASSWORD=FAKE_VALUE_1"}}))
    assert resolve_json_pointer({"a/b": {"~c": [5, 6]}}, "/a~1b/~0c/1") == 6
    with pytest.raises(ValueError):
        resolve_json_pointer({"a": [1]}, "/a/01")


# ---------------------------------------------------------------- T14
def test_t14_value_trace_passes_and_is_serialisable(fx):
    r = trace_view_cell(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"], fx["attempts"])
    assert failed(r) == [] and r["status"] == "verified" and r["ok"], [c for c in r["checks"] if c["ok"] is not True]
    assert r["sql_evidence"]["row"]["run_id"] == RUN_ID
    assert r["dataset"]["requested_coordinates"]["source"] == "request.json of manifest attempt /params"
    assert r["dataset"]["raw_value"] == 32.5
    assert r["dataset"]["request"]["params"]["api_key"] == "***redacted***"
    assert r["geo_enrichment"]["selected"]["json_pointer"] == "/results/1"
    assert r["dataset"]["grid_distance_km"] > 0
    json.dumps(r, default=str)


def test_t14_tampered_raw_is_detected(fx):
    p = fx["root"] / fx["raw_path"]
    p.write_bytes(p.read_bytes().replace(b"32.5", b"32.6"))
    r = trace_view_cell(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"])
    assert "sha256(raw bytes) = weather_values.raw_sha256" in failed(r)


def test_t14_static_mapping_is_detected(fx):
    c = next(c for c in fx["snap"]["cells"] if c["variable_id"] == 1 and c["valid_at"] == REF + timedelta(hours=5))
    c["json_pointer"] = "/hourly/temperature_2m/4"
    f = failed(trace_view_cell(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"]))
    assert "float(raw value) = DB value (no rounding)" in f
    assert "raw /hourly/time/4 (unixtime) = valid_at" in f


def test_t14_quarantined_cell_is_absent_not_filled(fx):
    r = trace_view_cell(108410, 2, REF + timedelta(hours=7), fx["snap"], fx["art"])
    assert not r["ok"] and r["checks"][0]["observed"] == "absent"


def test_t14_moving_avg_shows_all_three_inputs(fx):
    r = trace_moving_avg(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"], fx["attempts"])
    assert r["ok"], r["checks"]
    assert [i["json_pointer"] for i in r["inputs"]] == [f"/hourly/temperature_2m/{i}" for i in (3, 4, 5)]
    assert r["recomputed"] == pytest.approx(32.0) and r["missing_keys"] == []


def test_t14_moving_avg_gap_requires_null(fx):
    gap = REF + timedelta(hours=4)
    fx["snap"]["cells"] = [c for c in fx["snap"]["cells"] if not (c["variable_id"] == 1 and c["valid_at"] == gap)]
    key = (108410, 1, int((REF + timedelta(hours=5)).timestamp()))
    r = trace_moving_avg(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"])
    assert r["count"] == 2 and r["missing_keys"] == ["2026-11-24T13:00:00Z"] and not r["ok"]
    fx["snap"]["hourly"][key] = {"moving_avg_3h": None, "moving_avg_coverage": 2}
    assert trace_moving_avg(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"], fx["attempts"])["ok"]


# ---------------------------------------------------------------- quarantine
def test_quarantine_report_and_counters(fx):
    q = quarantine_report(fx["snap"], fx["art"])
    assert all(c["ok"] for c in q["checks"]), q["checks"]
    assert q["by_reason"] == {("humidity_out_of_range", 2): 1}
    assert all(c["ok"] for c in run_consistency(fx["snap"]))


def test_quarantine_stale_fill_is_detected(fx):
    fx["snap"]["cells"].append(dict(fx["snap"]["cells"][-1], variable_id=2, valid_at=REF + timedelta(hours=7), value=27.0))
    q = quarantine_report(fx["snap"], fx["art"])
    assert "no quarantined key is a live cell (no stale fill)" in [c["check"] for c in q["checks"] if not c["ok"]]


def test_quarantine_record_from_other_run_is_flagged(fx):
    """Shape of C03's fixture record: string run_id that is not the selected run."""
    fx["snap"]["run"]["manifest"]["quarantine"][0]["run_id"] = "c03-humidity-150-corrected"
    q = quarantine_report(fx["snap"], fx["art"])
    assert "records.run_id = selected run" in [c["check"] for c in q["checks"] if not c["ok"]]


# ---------------------------------------------------------------- snapshot reader (fake connection, like D02)
class FakeCursor:
    def __init__(self, conn):
        self.conn, self.rows = conn, []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        self.conn.statements.append(sql)
        r = self.conn.responses
        if sql == dashboard_quality.SESSION_SQL:
            self.rows = [r["session"]]
        elif sql in (dashboard_data.LATEST_PUBLISHED_SQL, dashboard_quality.TEST_PUBLISHED_SQL):
            self.rows = [{"run_id": r["run"]["run_id"]}] if r["run"] else []
        elif sql == dashboard_quality.RUN_SQL:
            self.rows = [r["run"]]
        elif sql == dashboard_quality.CELLS_SQL:
            self.rows = r["cells"]
        elif sql == dashboard_quality.CITIES_SQL:
            self.rows = r["cities"]
        elif sql == dashboard_quality.HOURLY_SQL:
            self.rows = r["hourly"]
        elif sql == dashboard_quality.VIEWDEF_SQL:
            self.rows = [{"enriched": "SELECT ...", "hourly": "SELECT ..."}]
        else:
            self.rows = []

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class FakeConn:
    def __init__(self, responses):
        self.responses, self.statements, self.closed = responses, [], False

    @contextmanager
    def transaction(self):
        try:
            yield
        finally:
            self.closed = True

    def cursor(self, **_):
        return FakeCursor(self)


def _responses(db="swm", is_test=False, hourly_run=8):
    run = {"run_id": 8, "is_test": is_test}
    return {"session": {"db": db, "usr": "swm_reader", "iso": "repeatable read", "ro": "on",
                        "can_insert": False, "can_update": False},
            "run": run, "cells": [], "cities": [],
            "hourly": [{"run_id": hourly_run, "city_id": 1, "variable_id": 1, "valid_at": REF,
                        "moving_avg_3h": None, "moving_avg_coverage": 1}]}


def test_reader_uses_d02_selection_in_one_read_only_snapshot(monkeypatch):
    monkeypatch.setenv("DB_NAME", "swm")
    conn = FakeConn(_responses())
    snap = dashboard_quality.read_quality_snapshot(conn, "production")
    assert conn.statements[0] == dashboard_quality.SET_SNAPSHOT_SQL
    assert dashboard_data.LATEST_PUBLISHED_SQL in conn.statements
    assert snap["run"]["run_id"] == 8 and conn.closed


def test_reader_rejects_view_row_from_other_run(monkeypatch):
    monkeypatch.setenv("DB_NAME", "swm")
    conn = FakeConn(_responses(hourly_run=7))
    with pytest.raises(dashboard_data.DashboardReadError, match="another run"):
        dashboard_quality.read_quality_snapshot(conn, "production")
    assert conn.closed


def test_reader_refuses_wrong_database_before_any_query(monkeypatch):
    monkeypatch.setenv("DB_NAME", "swm_test")
    conn = FakeConn(_responses(db="swm_test"))
    with pytest.raises(dashboard_quality.ModeGuardError):
        dashboard_quality.read_quality_snapshot(conn, "production")
    assert conn.statements == []


def test_reader_refuses_test_run_in_production(monkeypatch):
    monkeypatch.setenv("DB_NAME", "swm")
    with pytest.raises(dashboard_quality.ModeGuardError):
        dashboard_quality.read_quality_snapshot(FakeConn(_responses(is_test=True)), "production")


# ---------------------------------------------------------------- review RV-D05 cases
def test_t14_response_only_is_incomplete_not_verified(fx):
    """Only response.bin exists: no attempt metadata, no request.json, no SQL row -> not verified."""
    (fx["root"] / fx["d"] / "request.json").unlink()
    fx["snap"]["enriched"] = {}
    r = trace_view_cell(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"], attempts=None)
    assert r["status"] == "incomplete" and not r["ok"]
    unverified = [c["check"] for c in r["checks"] if c["ok"] is None]
    assert "request archived (request.json of this attempt)" in unverified
    assert "SQL: v_weather_enriched row for this key in the same snapshot" in unverified
    assert "attempt metadata for this raw file (manifest.cities.attempt_metadata_paths)" in unverified


def test_t14_missing_b07_files_is_incomplete(fx):
    fx["snap"]["b07_module"], fx["snap"]["lineage"] = False, {}
    r = trace_view_cell(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"], fx["attempts"])
    assert r["status"] == "incomplete"


def test_t14_sql_row_from_other_value_fails(fx):
    key = (108410, 1, int((REF + timedelta(hours=5)).timestamp()))
    fx["snap"]["enriched"][key] = dict(fx["snap"]["enriched"][key], value=99.0)
    r = trace_view_cell(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"], fx["attempts"])
    assert r["status"] == "failed" and "SQL: v_weather_enriched.value = source row" in failed(r)


def test_attempts_come_from_manifest_cities(fx):
    rep = fx["attempts"]
    assert all(c["ok"] for c in rep["checks"]), [c for c in rep["checks"] if c["ok"] is not True]
    assert [(r["attempt"], r["result"]) for r in rep["rows"]] == [(1, "failed"), (2, "success")]
    assert fx["raw_path"] in rep["by_raw_path"] and rep["cities"][0]["rejected_cells"] == 1


def test_failed_attempt_reason_shown_sanitized(fx):
    failed_row = fx["attempts"]["rows"][0]
    assert failed_row["error_type"].startswith("timeout") and "FAKE_VALUE_5" not in failed_row["error_type"]


def test_c05_forecast_3_manifest_has_four_attempts():
    """Real C05 manifest (evidence/tests/t06-cli/forecast-3.json): 4 cities x 1 attempt."""
    from weather_project.dashboard_checks import _attempt_paths
    manifest = json.loads((Path(__file__).with_name("fixtures") / "c05-forecast-3.json").read_text())
    pairs = _attempt_paths(manifest)
    assert len(pairs) == 4 == manifest["request_count"]
    assert sorted(c for c, _, _ in pairs) == [104515, 105343, 108410, 110336]
    assert len(manifest["quarantine"]) == manifest["rejected_cells"] == 1


def test_failed_run_attempts_from_error_details(fx):
    fx["snap"]["run"]["manifest"] = {}
    failed_meta = f"raw/source=forecast/city=108410/date=2026-11-24/run_id={RUN_ID}/attempt=1/response-meta.json"
    fx["snap"]["run"]["error_details"] = {"attempt_metadata_paths": [failed_meta]}
    rep = attempts_report(fx["snap"], fx["art"])
    assert [r["result"] for r in rep["rows"]] == ["failed"]


def test_attempts_missing_everywhere_is_unverified(fx):
    fx["snap"]["run"]["manifest"] = {}
    rep = attempts_report(fx["snap"], fx["art"])
    assert [c["ok"] for c in rep["checks"]] == [None]


def test_quarantine_file_must_match_manifest(fx):
    p = fx["root"] / f"quarantine/date=2026-11-24/run_id={RUN_ID}/rejected.jsonl"
    rec = json.loads(p.read_text())
    p.write_text(json.dumps(dict(rec, json_pointer="/hourly/relative_humidity_2m/8")) + "\n")
    q = quarantine_report(fx["snap"], fx["art"])
    assert "rejected.jsonl = manifest.quarantine (same keys)" in [c["check"] for c in q["checks"] if c["ok"] is False]


def test_t18_attempt_path_outside_root_is_rejected(fx):
    (fx["tmp"] / "secret.json").write_text('{"password": "FAKE_VALUE_4"}')
    fx["snap"]["run"]["manifest"]["cities"][0]["attempt_metadata_paths"].append("raw/../../../secret.json")
    rep = attempts_report(fx["snap"], fx["art"])
    assert "attempt metadata paths stay inside artifacts root" in [c["check"] for c in rep["checks"] if c["ok"] is False]
    assert all("FAKE_VALUE_4" not in json.dumps(r) for r in rep["rows"])


def test_t18_quarantine_record_outside_root_is_rejected(fx):
    fx["snap"]["run"]["manifest"]["quarantine"][0]["raw_path"] = "../../etc/passwd"
    q = quarantine_report(fx["snap"], fx["art"])
    bad = [c for c in q["checks"] if c["check"].startswith("raw_value") and c["ok"] is False]
    assert bad and "traversal" in bad[0]["observed"][0]


# ---------------------------------------------------------------- B07 verdict (approved lineage e421016)
def test_b07_verdict_controls_final_status(fx):
    from weather_project.dashboard_checks import add_b07_check
    at = REF + timedelta(hours=5)
    base = lambda: trace_view_cell(108410, 1, at, fx["snap"], fx["art"], fx["attempts"])
    assert add_b07_check(base(), {"ok": True, "result": {"run_id": RUN_ID}})["status"] == "verified"
    assert add_b07_check(base(), None)["status"] == "incomplete"            # test mode / B07 not run
    r = add_b07_check(base(), {"ok": False, "error": "Forecast manifest source mismatch"})
    assert r["status"] == "failed" and r["b07_trace"] == {"error": "Forecast manifest source mismatch"}
    m = add_b07_check(trace_moving_avg(108410, 1, at, fx["snap"], fx["art"], fx["attempts"]), {"ok": True, "result": {}})
    assert m["status"] == "verified" and "trace_hourly_metric" in m["checks"][-1]["check"]


def test_geo_uses_manifest_pointer_not_first_id_match(fx):
    """B07 fixture shape: an airport candidate with the SAME id sits before the city at /results/0."""
    city = fx["snap"]["cities"][108410]
    geo = {"results": [dict(city["source_record"], feature_code="AIRP"), city["source_record"]]}
    city["geo_raw_sha256"] = _write(fx["root"], city["geo_raw_path"], json.dumps(geo).encode())
    fx["snap"]["geo_runs"][GEO_RUN]["manifest"]["cities"][0]["raw_sha256"] = city["geo_raw_sha256"]
    r = trace_view_cell(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"], fx["attempts"])
    assert failed(r) == [] and r["geo_enrichment"]["selected"]["feature_code"] == "PPLC"


def test_geo_without_bootstrap_manifest_is_incomplete(fx):
    fx["snap"]["geo_runs"] = {}
    r = trace_view_cell(108410, 1, REF + timedelta(hours=5), fx["snap"], fx["art"], fx["attempts"])
    assert r["status"] == "incomplete" and failed(r) == []
