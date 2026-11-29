"""D05 checks shown on the quality/trace screen.

These do NOT replace B07's weather_project.lineage (trace_cell / trace_geography / trace_hourly_metric).
They are the screen's evidence checks: each one re-reads the current raw bytes and compares them with the
row the dashboard is showing from the same snapshot, so a static mapping cannot pass (D05 pitfall).

Column names follow docs/column-lineage.json (B07): ingestion_runs.kind / reference_hour / code_revision,
cities.name / admin_region / source_record, weather_values.unit / retrieved_at, v_hourly_analytics.moving_avg_3h.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from weather_project.artifacts_access import ArtifactAccessError, ArtifactsRoot, redact, resolve_json_pointer, sha256_hex

_POINTER_RE = re.compile(r"^/hourly/([a-z0-9_]+)/(\d+)$")
_SAFE_RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CHECKS_SCHEMA = "swm.d05.trace.v1"


def _epoch(dt: datetime) -> int:
    if dt.tzinfo is None:
        raise ValueError("naive datetime is not allowed")
    return int(dt.timestamp())


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if isinstance(dt, datetime) else dt


def _check(checks, name, ok, expected=None, observed=None, note=None):
    """ok: True pass, False fail, None = warning (cannot be verified with what exists)."""
    checks.append({"check": name, "ok": ok, "expected": expected, "observed": observed, "note": note})
    return ok


def _all_ok(checks) -> bool:
    return bool(checks) and all(c["ok"] is not False for c in checks)


def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


def _plain(v):
    return _iso(v) if isinstance(v, datetime) else v


# --------------------------------------------------------------------------- run counters
def run_consistency(snap: dict) -> list:
    run, checks = snap["run"], []
    exp, acc, rej = run["expected_cells"], run["accepted_cells"], run["rejected_cells"]
    _check(checks, "expected = accepted + rejected", exp == acc + rej, exp, acc + rej)
    total = run["inserted_cells"] + run["changed_cells"] + run["unchanged_cells"]
    _check(checks, "accepted = inserted + changed + unchanged", acc == total, acc, total)
    live = sum(1 for c in snap["cells"] if str(c["last_seen_run_id"]) == str(run["run_id"]))
    _check(checks, "live cells (last_seen_run_id = run) = accepted", live == acc, acc, live)
    want = "published" if rej == 0 else "published_with_quarantine"
    _check(checks, "status matches rejected count", run["status"] == want, want, run["status"])
    return checks


# --------------------------------------------------------------------------- geography
def verify_geography(city: dict, artifacts: ArtifactsRoot) -> dict:
    checks: list = []
    out = {"geo_run_id": city.get("geo_run_id"), "geo_raw_path": city.get("geo_raw_path"),
           "geo_retrieved_at_utc": _iso(city.get("geo_retrieved_at")), "selected": None, "checks": checks}
    try:
        raw = artifacts.read_bytes(city["geo_raw_path"])
    except ArtifactAccessError as e:
        _check(checks, "geocoding raw readable", False, "file inside artifacts root", e.code)
        return out
    _check(checks, "sha256(geocoding bytes) = cities.geo_raw_sha256", sha256_hex(raw) == city["geo_raw_sha256"],
           city["geo_raw_sha256"], sha256_hex(raw))
    results = (json.loads(raw).get("results") or [])
    idx = next((i for i, r in enumerate(results) if r.get("id") == city["city_id"]), None)
    if not _check(checks, "city_id present in geocoding results", idx is not None, city["city_id"],
                  [r.get("id") for r in results]):
        return out
    sel, ptr = results[idx], f"/results/{idx}"
    out["selected"] = {"json_pointer": ptr, **{k: sel.get(k) for k in (
        "id", "name", "country_code", "feature_code", "admin1", "timezone", "latitude", "longitude")}}
    out["rejected_candidates"] = [{"id": r.get("id"), "name": r.get("name"), "feature_code": r.get("feature_code")}
                                  for r in results if r.get("id") != city["city_id"]]
    for raw_key, col in (("country_code", "country_code"), ("feature_code", "feature_code"),
                         ("timezone", "timezone"), ("latitude", "latitude"), ("longitude", "longitude")):
        _check(checks, f"cities.{col} = raw {ptr}/{raw_key}", sel.get(raw_key) == city.get(col), city.get(col), sel.get(raw_key))
    # lineage: cities.admin_region <- /results/{index}/admin1, "Rename; allow missing region"
    _check(checks, f"cities.admin_region = raw {ptr}/admin1 (may be missing)",
           sel.get("admin1") == city.get("admin_region"), city.get("admin_region"), sel.get("admin1"))
    if city.get("source_record") is not None:
        _check(checks, f"cities.source_record = raw {ptr}", city["source_record"] == sel, "selected raw object",
               "equal" if city["source_record"] == sel else "different")
    _check(checks, "populated place, not airport (PPL*)", str(sel.get("feature_code", "")).startswith("PPL"),
           "PPL*", sel.get("feature_code"))
    return out


# --------------------------------------------------------------------------- one forecast cell
def verify_cell(cell: dict, run: dict, artifacts: ArtifactsRoot):
    checks: list = []
    d = {"raw_path": cell["raw_path"], "raw_sha256_db": cell["raw_sha256"], "json_pointer": cell["json_pointer"]}
    _check(checks, "cell belongs to selected run (last_seen_run_id)", str(cell["last_seen_run_id"]) == str(run["run_id"]),
           run["run_id"], cell["last_seen_run_id"])
    try:
        raw = artifacts.read_bytes(cell["raw_path"])
    except ArtifactAccessError as e:
        _check(checks, "raw file readable inside artifacts root", False, "readable", e.code, str(e))
        return checks, d
    d["raw_sha256_recomputed"] = sha256_hex(raw)
    _check(checks, "sha256(raw bytes) = weather_values.raw_sha256", d["raw_sha256_recomputed"] == cell["raw_sha256"],
           cell["raw_sha256"], d["raw_sha256_recomputed"])
    doc = json.loads(raw)

    m = _POINTER_RE.match(cell["json_pointer"])
    if not _check(checks, "pointer shape /hourly/<source_key>/<index>", m is not None, "/hourly/<key>/<i>", cell["json_pointer"]):
        return checks, d
    field, index = m.group(1), int(m.group(2))
    _check(checks, "pointer field = weather_variables.source_key", field == cell["source_key"], cell["source_key"], field)
    try:
        raw_value = resolve_json_pointer(doc, cell["json_pointer"])
    except (KeyError, IndexError, ValueError) as e:
        _check(checks, "pointer resolves in raw", False, cell["json_pointer"], repr(e))
        return checks, d
    d["raw_value"] = raw_value
    _check(checks, "raw value is int/float (not bool/string/null)", _is_number(raw_value), "number", type(raw_value).__name__)
    if _is_number(raw_value):
        _check(checks, "float(raw value) = DB value (no rounding)", float(raw_value) == cell["value"], cell["value"], raw_value)

    for ptr, expected, name in ((f"/hourly/time/{index}", _epoch(cell["valid_at"]), "(unixtime) = valid_at"),
                                (f"/hourly_units/{field}", cell["unit"], "= weather_values.unit")):
        try:
            got = resolve_json_pointer(doc, ptr)
        except (KeyError, IndexError, ValueError) as e:
            got = repr(e)
        _check(checks, f"raw {ptr} {name}", got == expected, expected, got)
    d["time_pointer"] = f"/hourly/time/{index}"

    if run.get("reference_hour"):
        offset = (_epoch(cell["valid_at"]) - _epoch(run["reference_hour"])) // 3600
        _check(checks, "index = hours since run.reference_hour (0..47)", offset == index and 0 <= index <= 47, offset, index)

    d["returned_coordinates"] = {"latitude": doc.get("latitude"), "longitude": doc.get("longitude"),
                                 "pointer": "/latitude, /longitude"}
    try:
        req = artifacts.read_json(artifacts.sibling(cell["raw_path"], "request.json"))
        params = req.get("params", req) if isinstance(req, dict) else {}
        d["request"] = redact({"url": req.get("url"), "params": params})
        d["requested_coordinates"] = {"latitude": params.get("latitude"), "longitude": params.get("longitude")}
        if run.get("reference_hour"):
            a = run["reference_hour"].astimezone(timezone.utc)
            for key, want in (("start_hour", a), ("end_hour", a + timedelta(hours=47))):
                w = want.strftime("%Y-%m-%dT%H:%M")
                _check(checks, f"request {key} matches reference_hour window", params.get(key) == w, w, params.get(key))
        _check(checks, "request hourly includes this variable", field in str(params.get("hourly", "")).split(","),
               field, params.get("hourly"))
    except ArtifactAccessError as e:
        _check(checks, "request.json beside raw", None, "request.json in the attempt folder", e.code,
               "Request not archived at the expected place; agree on the location with A.")
    except ValueError as e:
        _check(checks, "request.json is valid JSON", False, "JSON", repr(e))
    try:
        d["response_meta"] = redact(artifacts.read_json(artifacts.sibling(cell["raw_path"], "response-meta.json")))
    except (ArtifactAccessError, ValueError):
        d["response_meta"] = None
    return checks, d


def trace_view_cell(city_id: int, variable_id: int, valid_at: datetime, snap: dict, artifacts: ArtifactsRoot) -> dict:
    run, t = snap["run"], _epoch(valid_at)
    cell = next((c for c in snap["cells"] if c["city_id"] == city_id and c["variable_id"] == variable_id
                 and _epoch(c["valid_at"]) == t), None)
    res = {"schema": CHECKS_SCHEMA, "kind": "value_cell", "db_name": snap.get("db_name"), "run_mode": artifacts.run_mode,
           "generated_at_utc": _iso(datetime.now(timezone.utc)),
           "key": {"city_id": city_id, "variable_id": variable_id, "valid_at_utc": _iso(valid_at)},
           "job": {"program": "collect_cycle", "code_revision": run.get("code_revision"), "config_hash": run.get("config_hash")},
           "run": run_summary(run), "checks": [], "ok": False}
    if cell is None:
        _check(res["checks"], "cell is live in selected snapshot", False, "row with last_seen_run_id = run", "absent",
               "Quarantined or missing cells are not filled from an older run.")
        return res
    res["cell"] = {k: _plain(v) for k, v in cell.items()}
    checks, d = verify_cell(cell, run, artifacts)
    res["checks"] += checks
    res["dataset"] = {"source": "open-meteo forecast", "retrieved_at_utc": _iso(cell.get("retrieved_at")), **d}
    req, ret = d.get("requested_coordinates"), d.get("returned_coordinates")
    if req and ret and all(_is_number(v) for v in (req["latitude"], req["longitude"], ret["latitude"], ret["longitude"])):
        res["dataset"]["grid_distance_km"] = round(haversine_km(req["latitude"], req["longitude"], ret["latitude"], ret["longitude"]), 3)
    city = snap["cities"].get(city_id)
    if city:
        if req and _is_number(req.get("latitude")):
            _check(res["checks"], "requested coordinates = cities reference (not grid)",
                   (req["latitude"], req["longitude"]) == (city["latitude"], city["longitude"]),
                   [city["latitude"], city["longitude"]], [req["latitude"], req["longitude"]])
        geo = verify_geography(city, artifacts)
        res["geo_enrichment"] = geo
        res["checks"] += [dict(c, check="geo: " + c["check"]) for c in geo["checks"]]
    res["sql"] = sql_for(snap, "v_weather_enriched", "value")
    res["ok"] = _all_ok(res["checks"])
    return res


def trace_moving_avg(city_id: int, variable_id: int, valid_at: datetime, snap: dict, artifacts: ArtifactsRoot) -> dict:
    """moving_avg_3h: every contributing cell, window, coverage and formula; never one source cell."""
    run, t = snap["run"], _epoch(valid_at)
    contrib = sorted((c for c in snap["cells"] if c["city_id"] == city_id and c["variable_id"] == variable_id
                      and t - 7200 <= _epoch(c["valid_at"]) <= t), key=lambda c: c["valid_at"])
    present = {_epoch(c["valid_at"]) for c in contrib}
    row = snap.get("hourly", {}).get((city_id, variable_id, t))
    res = {"schema": CHECKS_SCHEMA, "kind": "derived:v_hourly_analytics.moving_avg_3h", "run": run_summary(run),
           "key": {"city_id": city_id, "variable_id": variable_id, "valid_at_utc": _iso(valid_at)},
           "window": {"from_utc": _iso(valid_at - timedelta(hours=2)), "to_utc": _iso(valid_at), "required_cells": 3},
           "expected_keys": [_iso(valid_at - timedelta(hours=h)) for h in (2, 1, 0)],
           "missing_keys": [_iso(valid_at - timedelta(hours=h)) for h in (2, 1, 0) if t - 3600 * h not in present],
           "formula": "AVG(value) over t-2h..t; NULL unless 3 cells", "inputs": [], "checks": []}
    all_ok = True
    for c in contrib:
        checks, d = verify_cell(c, run, artifacts)
        ok = _all_ok(checks)
        all_ok &= ok
        res["inputs"].append({"valid_at_utc": _iso(c["valid_at"]), "value": c["value"], "raw_path": c["raw_path"],
                              "json_pointer": c["json_pointer"],
                              "sha256_ok": d.get("raw_sha256_recomputed") == c["raw_sha256"], "all_checks_ok": ok})
    _check(res["checks"], "every input cell verified against raw", all_ok and bool(contrib), True, all_ok)
    n = len(contrib)
    res["count"], res["recomputed"] = n, (sum(c["value"] for c in contrib) / n if n == 3 else None)
    if row is None:
        _check(res["checks"], "view row loaded", None, "v_hourly_analytics row", "not loaded",
               "Views read only the latest non-test run; not available in test mode.")
    else:
        res["view_value"], res["view_coverage"] = row.get("moving_avg_3h"), row.get("moving_avg_coverage")
        _check(res["checks"], "moving_avg_coverage = cells found", res["view_coverage"] == n, n, res["view_coverage"])
        if n == 3:
            ok = res["view_value"] is not None and abs(res["view_value"] - res["recomputed"]) < 1e-9
            _check(res["checks"], "view = recomputed mean", ok, res["recomputed"], res["view_value"])
        else:
            _check(res["checks"], "gap/short window -> view is NULL", res["view_value"] is None, None, res["view_value"])
    res["sql"] = sql_for(snap, "v_hourly_analytics", "moving_avg_3h")
    res["ok"] = _all_ok(res["checks"])
    return res


def run_summary(run: dict) -> dict:
    keys = ("run_id", "kind", "is_test", "status", "reference_hour", "started_at", "finished_at", "published_at",
            "expected_cells", "accepted_cells", "rejected_cells", "inserted_cells", "changed_cells", "unchanged_cells")
    return {k: _plain(run.get(k)) for k in keys}


def sql_for(snap: dict, view: str, column: str) -> dict:
    lineage = snap.get("lineage") or {}
    return {"lineage_mapping": ((lineage.get("views") or {}).get(view, {}).get("columns") or {}).get(column),
            "upstream_mapping": (lineage.get("columns") or {}).get("weather_values.value"),
            "view_definition": (snap.get("view_sql") or {}).get(view),
            "live_filter": "weather_values.last_seen_run_id = selected run_id (same REPEATABLE READ snapshot)"}


# --------------------------------------------------------------------------- quarantine
def quarantine_report(snap: dict, artifacts: ArtifactsRoot) -> dict:
    run = snap["run"]
    run_id = str(run["run_id"])
    rel = (run.get("manifest") or {}).get("quarantine_path")
    if not rel and _SAFE_RUN_ID.match(run_id):  # run_id becomes part of a glob only after validation
        base = artifacts.root / "quarantine"
        hits = sorted(base.glob(f"date=*/run_id={run_id}/rejected.jsonl")) if base.is_dir() else []
        rel = str(hits[0].relative_to(artifacts.root)) if hits else None
    rep = {"path": rel, "records": [], "by_reason": {}, "checks": []}
    if rel is None:
        _check(rep["checks"], "quarantine file exists when rejected_cells > 0", run["rejected_cells"] == 0,
               run["rejected_cells"], "no file")
        return rep
    try:
        lines = artifacts.read_bytes(rel).decode("utf-8").splitlines()
    except ArtifactAccessError as e:
        _check(rep["checks"], "quarantine readable", False, rel, e.code)
        return rep
    recs = [json.loads(line) for line in lines if line.strip()]
    rep["records"] = [redact(r) for r in recs]
    rep["by_reason"] = dict(Counter((r.get("error_code"), r.get("variable_id")) for r in recs))
    _check(rep["checks"], "records = run.rejected_cells", len(recs) == run["rejected_cells"], run["rejected_cells"], len(recs))
    _check(rep["checks"], "records.run_id = selected run", all(str(r.get("run_id")) == run_id for r in recs), run_id,
           sorted({str(r.get("run_id")) for r in recs}))
    _check(rep["checks"], "records.is_test = run.is_test", all(r.get("is_test") is run["is_test"] for r in recs),
           run["is_test"], sorted({str(r.get("is_test")) for r in recs}))
    live = {(c["city_id"], c["variable_id"], _epoch(c["valid_at"])) for c in snap["cells"]
            if str(c["last_seen_run_id"]) == run_id}
    leaked, bad_raw = [], []
    for r in recs:
        try:
            k = (r["city_id"], r["variable_id"], _epoch(datetime.fromisoformat(r["valid_at_utc"].replace("Z", "+00:00"))))
            if k in live:
                leaked.append(list(k))
            raw = artifacts.read_bytes(r["raw_path"])
            if sha256_hex(raw) != r["raw_sha256"] or resolve_json_pointer(json.loads(raw), r["json_pointer"]) != r["raw_value"]:
                bad_raw.append(r["json_pointer"])
        except (ArtifactAccessError, KeyError, IndexError, ValueError) as e:
            bad_raw.append(f"{r.get('json_pointer')}: {getattr(e, 'code', type(e).__name__)}")
    _check(rep["checks"], "no quarantined key is a live cell (no stale fill)", not leaked, [], leaked)
    _check(rep["checks"], "raw_value / pointer / sha256 of each record match the raw file", not bad_raw, [], bad_raw)
    return rep
