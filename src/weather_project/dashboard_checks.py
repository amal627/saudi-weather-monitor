"""D05 checks shown on the quality/trace screen.

These do NOT replace B07's weather_project.lineage. They are the screen's evidence checks: each one
re-reads the current raw bytes and compares them with the rows of the same snapshot.

Result status (review RV-D05):
  verified   - every check passed
  incomplete - nothing failed, but a link could not be verified (request/attempt metadata, SQL view row,
               B07 mapping/module, ...). Shown as NOT verified.
  failed     - at least one check failed
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from weather_project.artifacts_access import (ArtifactAccessError, ArtifactsRoot, redact, resolve_json_pointer,
                                              sanitize_text, sha256_hex)

_POINTER_RE = re.compile(r"^/hourly/([a-z0-9_]+)/(\d+)$")
_SAFE_RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CHECKS_SCHEMA = "swm.d05.trace.v2"


def _epoch(dt: datetime) -> int:
    if dt.tzinfo is None:
        raise ValueError("naive datetime is not allowed")
    return int(dt.timestamp())


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if isinstance(dt, datetime) else dt


def _check(checks, name, ok, expected=None, observed=None, note=None):
    """ok: True pass, False fail, None = could not be verified (makes the result incomplete)."""
    checks.append({"check": name, "ok": ok, "expected": expected, "observed": observed,
                   "note": sanitize_text(note) if note else None})
    return ok


def status_of(checks) -> str:
    if not checks or any(c["ok"] is False for c in checks):
        return "failed"
    if any(c["ok"] is None for c in checks):
        return "incomplete"
    return "verified"


def _finish(res: dict) -> dict:
    res["status"] = status_of(res["checks"])
    res["ok"] = res["status"] == "verified"
    return res


def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


def _plain(v):
    return _iso(v) if isinstance(v, datetime) else v


def _err(e) -> str:
    return getattr(e, "code", type(e).__name__)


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


# --------------------------------------------------------------------------- attempts (run manifest)
def _attempt_paths(manifest: dict, error_details: dict | None = None) -> list:
    """Attempt metadata paths as the project stores them (B05 db.publish / B07 lineage):

    - published run: manifest["cities"][i]["attempt_metadata_paths"] (list, per city)
    - failed run:    ingestion_runs.error_details["attempt_metadata_paths"] (flat list)
    Returns [(city_id or None, path, manifest_city_entry or None)].
    """
    out = []
    for entry in (manifest or {}).get("cities") or []:
        if isinstance(entry, dict):
            for path in entry.get("attempt_metadata_paths") or []:
                out.append((entry.get("city_id"), path, entry))
    if not out:
        for path in (error_details or {}).get("attempt_metadata_paths") or []:
            out.append((None, path, None))
    return out


_PATH_ERRORS = ("traversal", "absolute_path", "outside_root", "mode_mismatch", "bad_characters", "empty_path")


def attempts_report(snap: dict, artifacts: ArtifactsRoot) -> dict:
    """Attempts of the SELECTED run: response-meta.json + request.json of every attempt, per city."""
    run = snap["run"]
    manifest = run.get("manifest") or {}
    rep = {"run_id": run["run_id"], "rows": [], "by_raw_path": {}, "cities": [], "checks": []}
    pairs = _attempt_paths(manifest, run.get("error_details"))
    if not pairs:
        _check(rep["checks"], "run has attempt_metadata_paths (manifest.cities or error_details)", None,
               "per-city attempt paths", "missing", "Attempts of this run cannot be shown from the run record.")
        return rep
    for city_id, path, entry in pairs:
        row = {"city_id": city_id, "city": (entry or {}).get("city_name"), "metadata_path": path}
        try:
            meta = artifacts.read_json(path)
        except ArtifactAccessError as e:
            row["read_error"] = _err(e)
            rep["rows"].append(row)
            continue
        except ValueError:
            row["read_error"] = "invalid_json"
            rep["rows"].append(row)
            continue
        try:  # request.json sits beside response-meta.json in the same attempt folder
            request = artifacts.read_json(artifacts.sibling(path, "request.json"))
        except (ArtifactAccessError, ValueError):
            request = None
        meta, request = redact(meta), redact(request)
        row.update({
            "attempt": (request or {}).get("attempt"),
            "response_status": meta.get("response_status"),
            "result": "success" if meta.get("raw_path") else "failed",
            "error_type": sanitize_text(meta["error_type"]) if meta.get("error_type") else None,
            "retrieved_at_utc": meta.get("retrieved_at_utc"),
            "finished_at_utc": (request or {}).get("finished_at_utc"),
            "raw_path": meta.get("raw_path"),
            "raw_sha256": meta.get("raw_sha256"),
            "request_archived": request is not None,
        })
        rep["rows"].append(row)
        if meta.get("raw_path"):
            rep["by_raw_path"][meta["raw_path"]] = {"meta": meta, "request": request, "manifest_entry": entry,
                                                    "metadata_path": path}

    bad = [r["metadata_path"] for r in rep["rows"] if r.get("read_error") in _PATH_ERRORS]
    _check(rep["checks"], "attempt metadata paths stay inside artifacts root", not bad, [], bad)
    unread = [r["metadata_path"] for r in rep["rows"] if r.get("read_error") and r["metadata_path"] not in bad]
    _check(rep["checks"], "every attempt metadata file readable", not unread, [], unread)
    if "request_count" in manifest:
        _check(rep["checks"], "attempts listed = manifest.request_count", len(pairs) == manifest["request_count"],
               manifest["request_count"], len(pairs))
    no_req = [r["metadata_path"] for r in rep["rows"] if not r.get("read_error") and not r.get("request_archived")]
    _check(rep["checks"], "request.json archived for every attempt", None if no_req else True, [], no_req,
           "Missing request leaves the source chain unverified." if no_req else None)

    entries = [e for e in manifest.get("cities") or [] if isinstance(e, dict)]
    if entries:
        rep["cities"] = [{k: e.get(k) for k in ("city_id", "city_name", "expected_cells", "accepted_cells",
                                                "rejected_cells", "requested_coordinates", "returned_coordinates",
                                                "raw_path", "raw_sha256", "retrieved_at_utc")} for e in entries]
        for col in ("expected_cells", "accepted_cells", "rejected_cells"):
            total = sum(int(e.get(col) or 0) for e in entries)
            _check(rep["checks"], f"sum(manifest.cities.{col}) = run.{col}", total == run.get(col), run.get(col), total)
        mism = []
        for e in entries:
            got = rep["by_raw_path"].get(e.get("raw_path"))
            if not got or got["meta"].get("raw_sha256") != e.get("raw_sha256") or got["metadata_path"] != e.get("metadata_path"):
                mism.append(e.get("city_id"))
        _check(rep["checks"], "each city's published raw/sha/metadata_path = its successful attempt", not mism, [], mism)
        run_cities = sorted({c["city_id"] for c in snap["cells"]})
        missing = [c for c in run_cities if c not in {e.get("city_id") for e in entries}]
        _check(rep["checks"], "every city of the run has a manifest entry", not missing, [], missing)
    return rep


# --------------------------------------------------------------------------- geography
def verify_geography(city: dict, artifacts: ArtifactsRoot, geo_run: dict | None = None) -> dict:
    """City reference -> bootstrap run manifest -> geocoding raw at the SELECTED pointer (B07 contract).

    The candidate is never searched by id: Open-Meteo may return several results for one place
    (B07's fixture has an airport with the same id). The pointer comes from
    geo_run.manifest.cities[city_id].selected_json_pointer.
    """
    checks: list = []
    out = {"geo_run_id": city.get("geo_run_id"), "geo_raw_path": city.get("geo_raw_path"),
           "geo_retrieved_at_utc": _iso(city.get("geo_retrieved_at")), "selected": None, "checks": checks}
    entry = None
    if not geo_run:
        _check(checks, "bootstrap run of cities.geo_run_id read in the same snapshot", None, city.get("geo_run_id"),
               "not loaded", "Selected pointer cannot be verified without the bootstrap manifest.")
    else:
        out["geo_run"] = {k: _plain(geo_run.get(k)) for k in ("run_id", "kind", "status", "is_test", "published_at")}
        _check(checks, "geo run is a published bootstrap", geo_run.get("kind") == "bootstrap"
               and geo_run.get("status") == "published", "bootstrap/published",
               f"{geo_run.get('kind')}/{geo_run.get('status')}")
        entries = [e for e in ((geo_run.get("manifest") or {}).get("cities") or [])
                   if isinstance(e, dict) and e.get("city_id") == city["city_id"]]
        if _check(checks, "one bootstrap manifest entry for this city", len(entries) == 1, 1, len(entries)):
            entry = entries[0]
            _check(checks, "manifest raw_path/sha256 = cities.geo_raw_path/geo_raw_sha256",
                   (entry.get("raw_path"), entry.get("raw_sha256")) == (city.get("geo_raw_path"), city.get("geo_raw_sha256")),
                   [city.get("geo_raw_path"), city.get("geo_raw_sha256")], [entry.get("raw_path"), entry.get("raw_sha256")])
    try:
        raw = artifacts.read_bytes(city["geo_raw_path"])
    except ArtifactAccessError as e:
        _check(checks, "geocoding raw readable", False, "file inside artifacts root", _err(e))
        return out
    _check(checks, "sha256(geocoding bytes) = cities.geo_raw_sha256", sha256_hex(raw) == city["geo_raw_sha256"],
           city["geo_raw_sha256"], sha256_hex(raw))
    doc = json.loads(raw)
    ptr = (entry or {}).get("selected_json_pointer")
    if not ptr:
        if entry is not None:
            _check(checks, "manifest has selected_json_pointer", None, "/results/<i>", "missing")
        return out
    try:
        sel = resolve_json_pointer(doc, ptr)
    except (KeyError, IndexError, ValueError) as e:
        _check(checks, f"selected pointer {ptr} resolves", False, ptr, type(e).__name__)
        return out
    out["selected"] = {"json_pointer": ptr, **{k: sel.get(k) for k in (
        "id", "name", "country_code", "feature_code", "admin1", "timezone", "latitude", "longitude")}}
    results = doc.get("results") or []
    out["other_candidates"] = [{"json_pointer": f"/results/{i}", "id": r.get("id"), "name": r.get("name"),
                                "feature_code": r.get("feature_code")}
                               for i, r in enumerate(results) if f"/results/{i}" != ptr]
    _check(checks, f"raw {ptr}/id = cities.city_id", sel.get("id") == city["city_id"], city["city_id"], sel.get("id"))
    for raw_key, col in (("country_code", "country_code"), ("feature_code", "feature_code"),
                         ("timezone", "timezone"), ("latitude", "latitude"), ("longitude", "longitude")):
        _check(checks, f"cities.{col} = raw {ptr}/{raw_key}", sel.get(raw_key) == city.get(col), city.get(col), sel.get(raw_key))
    _check(checks, f"cities.admin_region = raw {ptr}/admin1 (may be missing)",
           sel.get("admin1") == city.get("admin_region"), city.get("admin_region"), sel.get("admin1"))
    if city.get("source_record") is not None:
        _check(checks, f"cities.source_record = raw {ptr}", city["source_record"] == sel, "selected raw object",
               "equal" if city["source_record"] == sel else "different")
    _check(checks, "populated place, not airport (PPL*)", str(sel.get("feature_code", "")).startswith("PPL"),
           "PPL*", sel.get("feature_code"))
    return out


# --------------------------------------------------------------------------- one forecast cell
def _request_from(attempt: dict | None, artifacts: ArtifactsRoot, raw_path: str, checks: list):
    """Request of the attempt that produced raw_path: request.json from the manifest's attempt folder,
    else request.json beside the raw file. Missing -> unverified (incomplete)."""
    req = (attempt or {}).get("request")
    source = "request.json of manifest attempt"
    if not isinstance(req, dict):
        try:
            req = artifacts.read_json(artifacts.sibling(raw_path, "request.json"))
            source = "request.json beside raw"
        except (ArtifactAccessError, ValueError) as e:
            _check(checks, "request archived (request.json of this attempt)", None, "request params of this attempt",
                   _err(e), "Without the request the source chain is not verified.")
            return None
    params = req.get("params") if isinstance(req.get("params"), dict) else {}
    return {"source": source, "url": req.get("url"), "attempt": req.get("attempt"), "params": params}


def verify_cell(cell: dict, run: dict, artifacts: ArtifactsRoot, attempt_meta: dict | None = None):
    checks: list = []
    d = {"raw_path": cell["raw_path"], "raw_sha256_db": cell["raw_sha256"], "json_pointer": cell["json_pointer"]}
    _check(checks, "cell belongs to selected run (last_seen_run_id)", str(cell["last_seen_run_id"]) == str(run["run_id"]),
           run["run_id"], cell["last_seen_run_id"])
    try:
        raw = artifacts.read_bytes(cell["raw_path"])
    except ArtifactAccessError as e:
        _check(checks, "raw file readable inside artifacts root", False, "readable", _err(e))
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
        _check(checks, "pointer resolves in raw", False, cell["json_pointer"], type(e).__name__)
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
            got = type(e).__name__
        _check(checks, f"raw {ptr} {name}", got == expected, expected, got)
    d["time_pointer"] = f"/hourly/time/{index}"
    if run.get("reference_hour"):
        offset = (_epoch(cell["valid_at"]) - _epoch(run["reference_hour"])) // 3600
        _check(checks, "index = hours since run.reference_hour (0..47)", offset == index and 0 <= index <= 47, offset, index)

    d["returned_coordinates"] = {"latitude": doc.get("latitude"), "longitude": doc.get("longitude"),
                                 "source": "raw /latitude, /longitude"}
    meta = (attempt_meta or {}).get("meta") or {}
    entry = (attempt_meta or {}).get("manifest_entry") or {}
    if attempt_meta:
        d["attempt"] = {"metadata_path": attempt_meta.get("metadata_path"), "response_status": meta.get("response_status"),
                        "retrieved_at_utc": meta.get("retrieved_at_utc")}
        _check(checks, "attempt response-meta raw_sha256 = raw bytes", meta.get("raw_sha256") == d["raw_sha256_recomputed"],
               d["raw_sha256_recomputed"], meta.get("raw_sha256"))
    else:
        _check(checks, "attempt metadata for this raw file (manifest.cities.attempt_metadata_paths)", None,
               "attempt of the selected run", "not found")
    if entry:
        _check(checks, "manifest city entry raw_sha256 = raw bytes", entry.get("raw_sha256") == d["raw_sha256_recomputed"],
               d["raw_sha256_recomputed"], entry.get("raw_sha256"))
        rc = entry.get("returned_coordinates") or {}
        _check(checks, "manifest returned_coordinates = raw /latitude,/longitude",
               [rc.get("latitude"), rc.get("longitude")] == [doc.get("latitude"), doc.get("longitude")],
               [doc.get("latitude"), doc.get("longitude")], [rc.get("latitude"), rc.get("longitude")])

    req = _request_from(attempt_meta, artifacts, cell["raw_path"], checks)
    if req:
        params = req["params"]
        d["request"] = redact(req)
        d["requested_coordinates"] = {"latitude": params.get("latitude"), "longitude": params.get("longitude"),
                                      "source": req["source"] + " /params"}
        if entry.get("requested_coordinates"):
            mrq = entry["requested_coordinates"]
            _check(checks, "request params lat/lon = manifest requested_coordinates",
                   [params.get("latitude"), params.get("longitude")] == [mrq.get("latitude"), mrq.get("longitude")],
                   [mrq.get("latitude"), mrq.get("longitude")], [params.get("latitude"), params.get("longitude")])
        if run.get("reference_hour"):
            a = run["reference_hour"].astimezone(timezone.utc)
            for key, want in (("start_hour", a), ("end_hour", a + timedelta(hours=47))):
                w = want.strftime("%Y-%m-%dT%H:%M")
                _check(checks, f"request {key} matches reference_hour window", params.get(key) == w, w, params.get(key))
        _check(checks, "request hourly includes this variable", field in str(params.get("hourly", "")).split(","),
               field, params.get("hourly"))
    return checks, d


def _sql_link(snap: dict, cell: dict, checks: list) -> dict:
    """Same-run SQL evidence: the v_weather_enriched row of this key, read in the same snapshot."""
    key = (cell["city_id"], cell["variable_id"], _epoch(cell["valid_at"]))
    row = (snap.get("enriched") or {}).get(key)
    query = ("SELECT run_id, value, raw_path, raw_sha256, json_pointer FROM public.v_weather_enriched "
             f"WHERE city_id = {cell['city_id']} AND variable_id = {cell['variable_id']} "
             f"AND valid_at = '{_iso(cell['valid_at'])}'")
    if row is None:
        _check(checks, "SQL: v_weather_enriched row for this key in the same snapshot", None, "1 row", "none",
               "Views serve only the latest non-test run; in test mode SQL linkage cannot be verified.")
        return {"query": query, "row": None}
    for col, want in (("run_id", snap["run"]["run_id"]), ("value", cell["value"]), ("raw_path", cell["raw_path"]),
                      ("raw_sha256", cell["raw_sha256"]), ("json_pointer", cell["json_pointer"])):
        _check(checks, f"SQL: v_weather_enriched.{col} = source row", row.get(col) == want, want, row.get(col))
    return {"query": query, "row": {k: _plain(v) for k, v in row.items() if k in (
        "run_id", "city_id", "variable_id", "valid_at", "value", "unit", "raw_path", "raw_sha256", "json_pointer")}}


def _lineage_checks(snap: dict, view: str, column: str, checks: list) -> dict:
    sql = sql_for(snap, view, column)
    _check(checks, f"B07 mapping docs/column-lineage.json -> {view}.{column}", True if sql["lineage_mapping"] else None,
           "mapping", "present" if sql["lineage_mapping"] else "missing")
    _check(checks, f"live SQL definition of {view}", True if sql["view_definition"] else None, "pg_get_viewdef",
           "present" if sql["view_definition"] else "missing")
    return sql


def trace_view_cell(city_id: int, variable_id: int, valid_at: datetime, snap: dict, artifacts: ArtifactsRoot,
                    attempts: dict | None = None) -> dict:
    run, t = snap["run"], _epoch(valid_at)
    cell = next((c for c in snap["cells"] if c["city_id"] == city_id and c["variable_id"] == variable_id
                 and _epoch(c["valid_at"]) == t), None)
    res = {"schema": CHECKS_SCHEMA, "kind": "value_cell", "db_name": snap.get("db_name"), "run_mode": artifacts.run_mode,
           "generated_at_utc": _iso(datetime.now(timezone.utc)),
           "key": {"city_id": city_id, "variable_id": variable_id, "valid_at_utc": _iso(valid_at)},
           "job": {"program": "collect_cycle", "code_revision": run.get("code_revision"), "config_hash": run.get("config_hash")},
           "run": run_summary(run), "checks": []}
    if cell is None:
        _check(res["checks"], "cell is live in selected snapshot", False, "row with last_seen_run_id = run", "absent",
               "Quarantined or missing cells are not filled from an older run.")
        return _finish(res)
    res["cell"] = {k: _plain(v) for k, v in cell.items()}
    meta = (attempts or {}).get("by_raw_path", {}).get(cell["raw_path"])
    checks, d = verify_cell(cell, run, artifacts, meta)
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
        geo = verify_geography(city, artifacts, (snap.get("geo_runs") or {}).get(city.get("geo_run_id")))
        res["geo_enrichment"] = geo
        res["checks"] += [dict(c, check="geo: " + c["check"]) for c in geo["checks"]]
    else:
        _check(res["checks"], "city reference row present", False, city_id, None)
    res["sql_evidence"] = _sql_link(snap, cell, res["checks"])
    res["sql"] = _lineage_checks(snap, "v_weather_enriched", "value", res["checks"])
    return _finish(res)


def trace_moving_avg(city_id: int, variable_id: int, valid_at: datetime, snap: dict, artifacts: ArtifactsRoot,
                     attempts: dict | None = None) -> dict:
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
    statuses = []
    for c in contrib:
        meta = (attempts or {}).get("by_raw_path", {}).get(c["raw_path"])
        checks, d = verify_cell(c, run, artifacts, meta)
        st_ = status_of(checks)
        statuses.append(st_)
        res["inputs"].append({"valid_at_utc": _iso(c["valid_at"]), "value": c["value"], "raw_path": c["raw_path"],
                              "json_pointer": c["json_pointer"],
                              "sha256_ok": d.get("raw_sha256_recomputed") == c["raw_sha256"], "status": st_})
    agg = "failed" if (not contrib or "failed" in statuses) else ("incomplete" if "incomplete" in statuses else "verified")
    _check(res["checks"], "every input cell verified against raw", {"verified": True, "incomplete": None}.get(agg, False),
           "verified", agg)
    n = len(contrib)
    res["count"], res["recomputed"] = n, (sum(c["value"] for c in contrib) / n if n == 3 else None)
    if row is None:
        _check(res["checks"], "SQL: v_hourly_analytics row in the same snapshot", None, "1 row", "none",
               "Views serve only the latest non-test run; not available in test mode.")
    else:
        res["view_value"], res["view_coverage"] = row.get("moving_avg_3h"), row.get("moving_avg_coverage")
        _check(res["checks"], "moving_avg_coverage = cells found", res["view_coverage"] == n, n, res["view_coverage"])
        if n == 3:
            ok = res["view_value"] is not None and abs(res["view_value"] - res["recomputed"]) < 1e-9
            _check(res["checks"], "view = recomputed mean", ok, res["recomputed"], res["view_value"])
        else:
            _check(res["checks"], "gap/short window -> view is NULL", res["view_value"] is None, None, res["view_value"])
    res["sql"] = _lineage_checks(snap, "v_hourly_analytics", "moving_avg_3h", res["checks"])
    return _finish(res)


def add_b07_check(result: dict, b07: dict | None) -> dict:
    """Attach B07's own verdict (weather_project.lineage, approved e421016) for the same key and run.

    b07 = {"ok": True, "result": {...}} | {"ok": False, "error": "..."} | None (not run: test mode / unavailable).
    B07 raises TraceError on the first broken link, so ok=False fails the trace and None leaves it incomplete.
    """
    name = ("B07 lineage.trace_cell (same run and key)" if result["kind"] == "value_cell"
            else "B07 lineage.trace_hourly_metric('moving_avg_3h') (same run and key)")
    if b07 is None:
        _check(result["checks"], name, None, "B07 verdict", "not run",
               "B07 capture_trace_snapshot serves only the production database swm.")
    else:
        _check(result["checks"], name, b07.get("ok"), "PASS", "PASS" if b07.get("ok") else b07.get("error"),
               b07.get("note"))
        result["b07_trace"] = b07.get("result") if b07.get("ok") else {"error": b07.get("error")}
    return _finish(result)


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
    """Quarantine of the SELECTED run: manifest["quarantine"] (committed with the run) and, if present,
    quarantine/date=*/run_id=<id>/rejected.jsonl. Both must agree."""
    run = snap["run"]
    run_id = str(run["run_id"])
    manifest = run.get("manifest") or {}
    rel = manifest.get("quarantine_path")
    if not rel and _SAFE_RUN_ID.match(run_id):  # run_id becomes part of a glob only after validation
        base = artifacts.root / "quarantine"
        hits = sorted(base.glob(f"date=*/run_id={run_id}/rejected.jsonl")) if base.is_dir() else []
        rel = str(hits[0].relative_to(artifacts.root)) if hits else None
    rep = {"run_id": run_id, "path": rel, "source": None, "records": [], "by_reason": {}, "checks": []}
    file_recs = None
    if rel:
        try:
            file_recs = [json.loads(line) for line in artifacts.read_bytes(rel).decode("utf-8").splitlines() if line.strip()]
        except ArtifactAccessError as e:
            _check(rep["checks"], "quarantine path inside artifacts root and readable", False, "readable", _err(e))
        except ValueError:
            _check(rep["checks"], "quarantine file is valid JSONL", False, "JSONL", "invalid")
    man_recs = manifest.get("quarantine") if isinstance(manifest.get("quarantine"), list) else None
    if man_recs is not None:
        recs, rep["source"] = man_recs, "ingestion_runs.manifest.quarantine"
        if file_recs is not None:
            key = lambda r: (r.get("city_id"), r.get("variable_id"), r.get("valid_at_utc"), r.get("json_pointer"))
            _check(rep["checks"], "rejected.jsonl = manifest.quarantine (same keys)",
                   sorted(map(key, file_recs)) == sorted(map(key, man_recs)), len(man_recs), len(file_recs))
    elif file_recs is not None:
        recs, rep["source"] = file_recs, rel
    else:
        _check(rep["checks"], "quarantine recorded when rejected_cells > 0", run["rejected_cells"] == 0,
               run["rejected_cells"], "no manifest.quarantine and no file")
        return rep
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
            bad_raw.append(f"{r.get('json_pointer')}: {_err(e)}")
    _check(rep["checks"], "no quarantined key is a live cell (no stale fill)", not leaked, [], leaked)
    _check(rep["checks"], "raw_value / pointer / sha256 of each record match the raw file", not bad_raw, [], bad_raw)
    return rep
