"""D05 / T14: seed ONE synthetic published forecast run into an ISOLATED local PostgreSQL.

Ported from B07's approved T14 fixture (tests/test_lineage.py::verified_snapshot, e421016), with two
differences: the data is kept (the dashboard must read it) and Jeddah has a failed first attempt
(timeout) so the screen shows a real failed-attempt row.

Safety (refuses to run otherwise):
  - container label swm.purpose = d05-synthetic-test, database = swm, all tables empty
  - artifacts root must be empty and must not be named "test"
  - synthetic values only; no network; password only from the environment

Usage (from the repository root):
  PYTHONPATH=src python scripts/d05_seed_synthetic_production.py <artifacts_root>
Environment: D05_SYNTH_CONTAINER, D05_SYNTH_PORT, D05_SYNTH_ADMIN, D05_SYNTH_PASSWORD
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from weather_project.lineage import FORECAST_URL, GEOCODING_URL
from weather_project.quality import APPROVED_CITY_IDS
from weather_project.settings import EXPECTED_VARIABLES

ANCHOR = datetime(2026, 1, 1, tzinfo=timezone.utc)
CITIES = ((104515, "Makkah", "Mecca"), (105343, "Jeddah", "Jeddah"),
          (108410, "Riyadh", "Riyadh"), (110336, "Dammam", "Dammam"))
GEO_RUN, FORECAST_RUN = 1, 2


def fail(msg: str):
    print(f"STOP: {msg}", file=sys.stderr)
    raise SystemExit(2)


def write_attempt(root, source, city_id, run_id, attempt, when, params, payload=None, error_type=None, **meta):
    folder = f"raw/source={source}/city={city_id}/date={when.date().isoformat()}/run_id={run_id}/attempt={attempt}"
    (root / folder).mkdir(parents=True, exist_ok=True)
    raw_path = digest = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        raw_path = f"{folder}/response.bin"
        (root / raw_path).write_bytes(body)
        digest = hashlib.sha256(body).hexdigest()
    request = {"method": "GET", "source": source, "city": str(city_id), "run_id": str(run_id), "attempt": attempt,
               "is_test": False, "finished_at_utc": when.isoformat(),
               "url": FORECAST_URL if source == "forecast" else GEOCODING_URL, "params": params}
    metadata = {"raw_path": raw_path, "raw_sha256": digest, "response_status": 200 if payload is not None else None,
                "retrieved_at_utc": when.isoformat() if payload is not None else None, "error_type": error_type, **meta}
    (root / folder / "request.json").write_text(json.dumps(request), encoding="utf-8")
    (root / folder / "response-meta.json").write_text(json.dumps(metadata), encoding="utf-8")
    return raw_path, digest, f"{folder}/response-meta.json"


def build(root: Path):
    geo_time, fc_time = ANCHOR - timedelta(minutes=10), ANCHOR + timedelta(minutes=5)
    specs = [{"city_id": c, "name": n, "query": q} for c, n, q in CITIES]
    geo_config = {"cities": specs, "is_test": False}
    geo_manifest = {"run_id": GEO_RUN, "kind": "bootstrap", "status": "published", "is_test": False, "cities": []}
    cities, rows, manifest_cities = [], [], []
    for i, spec in enumerate(specs):
        cid = spec["city_id"]
        coords = {"latitude": 21.0 + i, "longitude": 39.0 + i}
        cand = {"id": cid, "name": spec["name"], "country_code": "SA", "feature_code": "PPLA",
                "timezone": "Asia/Riyadh", "admin1": "Synthetic", **coords}
        geo_path, geo_hash, _ = write_attempt(
            root, "geocoding", cid, GEO_RUN, 1, geo_time,
            {"name": spec["query"], "countryCode": "SA", "count": 20, "language": "en", "format": "json"},
            {"results": [{**cand, "feature_code": "AIRP"}, cand]})
        geo_manifest["cities"].append({"city_id": cid, "query": spec["query"], "raw_path": geo_path,
                                       "raw_sha256": geo_hash, "retrieved_at_utc": geo_time.isoformat(),
                                       "selected_json_pointer": "/results/1"})
        cities.append({"city_id": cid, "name": spec["name"], "timezone": "Asia/Riyadh", "country_code": "SA",
                       "feature_code": "PPLA", "admin_region": "Synthetic", "source_record": cand,
                       "geo_retrieved_at": geo_time, "geo_raw_path": geo_path, "geo_raw_sha256": geo_hash, **coords})

        returned = {"latitude": coords["latitude"] + 0.01, "longitude": coords["longitude"] + 0.01}
        params = {**coords, "hourly": "temperature_2m,relative_humidity_2m,apparent_temperature",
                  "start_hour": ANCHOR.strftime("%Y-%m-%dT%H:%M"),
                  "end_hour": (ANCHOR + timedelta(hours=47)).strftime("%Y-%m-%dT%H:%M"),
                  "timezone": "GMT", "timeformat": "unixtime", "temperature_unit": "celsius"}
        payload = {**returned, "timezone": "GMT", "utc_offset_seconds": 0,
                   "hourly_units": {"time": "unixtime", "temperature_2m": "°C", "relative_humidity_2m": "%",
                                    "apparent_temperature": "°C"},
                   "hourly": {"time": [int(ANCHOR.timestamp()) + h * 3600 for h in range(48)],
                              "temperature_2m": [30 + h + i for h in range(48)],
                              "relative_humidity_2m": [60] * 48,
                              "apparent_temperature": [32 + h + i for h in range(48)]}}
        attempts, attempt_no = [], 1
        if spec["name"] == "Jeddah":  # failed first attempt, as clients.py archives it
            _, _, failed_meta = write_attempt(root, "forecast", cid, FORECAST_RUN, 1, fc_time - timedelta(seconds=30),
                                              params, None, error_type="timeout")
            attempts.append(failed_meta)
            attempt_no = 2
        raw_path, digest, meta_path = write_attempt(root, "forecast", cid, FORECAST_RUN, attempt_no, fc_time, params,
                                                    payload, requested_coordinates=coords, returned_coordinates=returned)
        attempts.append(meta_path)
        for vid, (field, unit) in EXPECTED_VARIABLES.items():
            for h in range(48):
                rows.append({"city_id": cid, "variable_id": vid, "valid_at": ANCHOR + timedelta(hours=h),
                             "value": float(payload["hourly"][field][h]), "unit": unit, "retrieved_at": fc_time,
                             "raw_path": raw_path, "raw_sha256": digest, "json_pointer": f"/hourly/{field}/{h}"})
        manifest_cities.append({"city_id": cid, "city_name": spec["name"], "expected_cells": 144,
                                "accepted_cells": 144, "rejected_cells": 0, "raw_path": raw_path,
                                "raw_sha256": digest, "metadata_path": meta_path,
                                "retrieved_at_utc": fc_time.isoformat(), "attempt_metadata_paths": attempts,
                                "requested_coordinates": coords, "returned_coordinates": returned})
    manifest = {"run_id": FORECAST_RUN, "kind": "forecast", "status": "published", "is_test": False,
                "reference_hour": ANCHOR.isoformat(), "expected_cells": 576, "accepted_cells": 576,
                "rejected_cells": 0, "request_count": sum(len(c["attempt_metadata_paths"]) for c in manifest_cities),
                "quarantine": [], "cities": manifest_cities}
    return geo_config, geo_manifest, geo_time, fc_time, cities, rows, manifest


def main():
    if len(sys.argv) != 2:
        fail("usage: d05_seed_synthetic_production.py <artifacts_root>")
    root = Path(sys.argv[1]).expanduser().resolve()
    if root.name == "test":
        fail("production synthetic root must not be named 'test'")
    if root.exists() and any(root.iterdir()):
        fail(f"artifacts root is not empty: {root}")
    container = os.environ.get("D05_SYNTH_CONTAINER", "swm-d05-trace-test")
    label = subprocess.check_output(["docker", "inspect", "-f", '{{index .Config.Labels "swm.purpose"}}', container],
                                    text=True).strip()
    if label != "d05-synthetic-test":
        fail(f"container {container} label is {label!r}, expected d05-synthetic-test")
    if set(APPROVED_CITY_IDS) != {c for c, _, _ in CITIES}:
        fail("approved city IDs changed; update the synthetic city list")

    root.mkdir(parents=True, exist_ok=True)
    geo_config, geo_manifest, geo_time, fc_time, cities, rows, manifest = build(root)
    with psycopg.connect(host="127.0.0.1", port=int(os.environ["D05_SYNTH_PORT"]), dbname="swm",
                         user=os.environ["D05_SYNTH_ADMIN"], password=os.environ["D05_SYNTH_PASSWORD"],
                         autocommit=True) as conn:
        if conn.execute("SELECT current_database()").fetchone()[0] != "swm":
            fail("database is not swm")
        for table in ("cities", "ingestion_runs", "weather_values"):
            if conn.execute(f"SELECT COUNT(*) FROM public.{table}").fetchone()[0]:
                fail(f"table {table} is not empty")
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        config_hash = hashlib.sha256(json.dumps({"alert_threshold_c": 40}, sort_keys=True).encode()).hexdigest()
        with conn.transaction():
            conn.execute("""INSERT INTO public.ingestion_runs (run_id, kind, is_test, status, reference_hour, started_at,
                                finished_at, published_at, config_snapshot, manifest, code_revision)
                            OVERRIDING SYSTEM VALUE VALUES (%s, 'bootstrap', FALSE, 'published', %s, %s, %s, %s, %s, %s, %s)""",
                         (GEO_RUN, ANCHOR, geo_time, geo_time, geo_time, Jsonb(geo_config), Jsonb(geo_manifest), revision))
            conn.execute("""INSERT INTO public.ingestion_runs (run_id, kind, is_test, status, reference_hour, started_at,
                                finished_at, published_at, config_snapshot, config_hash, manifest, code_revision,
                                expected_cells, accepted_cells, rejected_cells,
                                inserted_cells, changed_cells, unchanged_cells)
                            OVERRIDING SYSTEM VALUE VALUES (%s, 'forecast', FALSE, 'published', %s, %s, %s, %s, %s, %s, %s, %s,
                                576, 576, 0, 576, 0, 0)""",
                         (FORECAST_RUN, ANCHOR, ANCHOR, fc_time, fc_time, Jsonb({"alert_threshold_c": 40}),
                          config_hash, Jsonb(manifest), revision))
            for c in cities:
                conn.execute("""INSERT INTO public.cities (city_id, name, latitude, longitude, timezone, country_code,
                                    feature_code, admin_region, source_record, geo_run_id, geo_retrieved_at,
                                    geo_raw_path, geo_raw_sha256)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                             (c["city_id"], c["name"], c["latitude"], c["longitude"], c["timezone"], c["country_code"],
                              c["feature_code"], c["admin_region"], Jsonb(c["source_record"]), GEO_RUN,
                              c["geo_retrieved_at"], c["geo_raw_path"], c["geo_raw_sha256"]))
            for r in rows:
                conn.execute("""INSERT INTO public.weather_values (city_id, variable_id, valid_at, value, unit,
                                    retrieved_at, raw_path, raw_sha256, json_pointer, first_seen_run_id,
                                    last_seen_run_id, last_changed_run_id, first_seen_at, last_seen_at, last_changed_at)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                             (r["city_id"], r["variable_id"], r["valid_at"], r["value"], r["unit"], r["retrieved_at"],
                              r["raw_path"], r["raw_sha256"], r["json_pointer"], FORECAST_RUN, FORECAST_RUN,
                              FORECAST_RUN, r["retrieved_at"], r["retrieved_at"], r["retrieved_at"]))
        counts = conn.execute("""SELECT (SELECT COUNT(*) FROM cities), (SELECT COUNT(*) FROM ingestion_runs),
                                        (SELECT COUNT(*) FROM weather_values)""").fetchone()
    print(json.dumps({"artifacts_root": str(root), "forecast_run_id": FORECAST_RUN, "bootstrap_run_id": GEO_RUN,
                      "cities": counts[0], "runs": counts[1], "cells": counts[2],
                      "request_count": manifest["request_count"], "synthetic": True}, indent=2))


if __name__ == "__main__":
    main()
