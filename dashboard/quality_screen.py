"""D05 screen: Quality, Quarantine, and Traceability. Called from the "Quality & Trace" tab in dashboard/app.py."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from weather_project.artifacts_access import ArtifactAccessError, ArtifactsRoot, sanitize_text
from weather_project.dashboard_checks import (add_b07_check, attempts_report, quarantine_report, run_consistency,
                                              trace_moving_avg, trace_view_cell)
from weather_project import dashboard_data
from weather_project.dashboard_data import DashboardReadError, dashboard_connection
from weather_project.dashboard_quality import ModeGuardError, check_mode, read_quality_snapshot

LOCAL_TZ = ZoneInfo(os.environ.get("DISPLAY_TIMEZONE", "Asia/Riyadh"))
STATUS_LABELS = {"published": "Published", "published_with_quarantine": "Published with quarantine", "failed": "Failed",
             "running": "Running", "deferred": "Deferred", "abandoned": "Abandoned"}


@st.cache_data(ttl=20, show_spinner=False)
def _snapshot(run_mode: str) -> dict:
    try:
        with dashboard_connection() as conn:  # D02: enforces swm_reader + dict_row
            return read_quality_snapshot(conn, run_mode)
    except (DashboardReadError, ModeGuardError):
        raise
    except Exception as exc:  # only DB errors become DashboardReadError, like D02
        pg = dashboard_data.psycopg
        if pg is None or not isinstance(exc, pg.Error):
            raise
        raise DashboardReadError("Unable to connect to the dashboard database") from exc


def _b07_trace(kind: str, city_id: int, variable_id: int, valid_at, run_id, artifacts_root) -> dict | None:
    """Run B07's approved lineage on a fresh read-only snapshot; it must select the same run."""
    try:
        from weather_project import lineage
    except Exception as exc:  # module missing or not importable here
        return {"ok": None, "error": f"weather_project.lineage not importable ({type(exc).__name__})",
                "note": "B07 files missing or environment incomplete."}
    try:
        with dashboard_connection() as conn:
            captured = lineage.capture_trace_snapshot(conn)
        if captured["run_id"] != run_id:
            return {"ok": False, "error": f"B07 snapshot selected run {captured['run_id']}, screen shows {run_id}"}
        if kind == "value":
            out = lineage.trace_cell(city_id, variable_id, valid_at, captured, artifacts_dir=artifacts_root)
        else:
            out = lineage.trace_hourly_metric("moving_avg_3h", city_id, variable_id, valid_at, captured,
                                              artifacts_dir=artifacts_root)
        return {"ok": True, "result": out}
    except lineage.TraceError as exc:
        return {"ok": False, "error": sanitize_text(exc)}
    except Exception as exc:
        pg = dashboard_data.psycopg
        if pg is not None and isinstance(exc, pg.Error):
            return {"ok": None, "error": "database error during B07 snapshot", "note": type(exc).__name__}
        raise


def _local(dt) -> str:
    return dt.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M") if isinstance(dt, datetime) else "—"


def _json(o) -> str:
    return json.dumps(o, ensure_ascii=False, default=lambda x: x.isoformat() if isinstance(x, datetime) else str(x))


def _checks_table(checks: list):
    st.dataframe([{"": "✅" if c["ok"] else ("⚠️" if c["ok"] is None else "❌"), "Check": c["check"],
                   "Expected": sanitize_text(_json(c["expected"])), "Observed": sanitize_text(_json(c["observed"])),
                   "Note": c.get("note") or ""} for c in checks],
                 hide_index=True, use_container_width=True)


def render_quality_trace(run_mode: str | None = None):
    """run_mode comes from app.py (same switch as D03's TEST_MODE); RUN_MODE env is the fallback."""
    st.header("Quality, Quarantine, and Traceability")
    run_mode = (run_mode or os.environ.get("RUN_MODE", "production")).strip().lower()
    try:
        check_mode(run_mode, os.environ.get("DB_NAME", ""))
        root = os.environ.get("ARTIFACTS_DIR", "")
        if not root or not os.path.isdir(root):
            raise ArtifactAccessError("config_missing", f"ARTIFACTS_DIR not found: {root or '(unset)'}")
        artifacts = ArtifactsRoot.create(root, run_mode)  # same mode as the DB check
        snap = _snapshot(run_mode)
    except (ModeGuardError, ArtifactAccessError) as e:
        st.error(f"Read blocked by test/production isolation: {sanitize_text(e)}")
        return
    except DashboardReadError as e:
        st.error(f"Could not read a consistent snapshot: {sanitize_text(e)}. Data unavailable.")
        return

    s = snap["session"]
    badge = "🧪 TEST — swm_test" if run_mode == "test" else "🟢 PRODUCTION — swm"
    st.caption(f"{badge} · isolation={s['iso']} · read_only={s['ro']} · user={s['usr']}")
    if s["can_insert"] or s["can_update"]:
        st.error("Dashboard access requires the read-only swm_reader role (T17).")

    run = snap["run"]
    if run is None:
        st.warning("No published forecast is available.")
        return

    st.subheader("Latest Publication")
    c = st.columns(4)
    c[0].metric("Status", STATUS_LABELS.get(run["status"], run["status"]))
    c[1].metric("Reference Time (Saudi Arabia)", _local(run["reference_hour"]))
    age = int((datetime.now(timezone.utc) - run["finished_at"]).total_seconds() // 60) if run.get("finished_at") else None
    c[2].metric("Time Since Retrieval", f"{age} min" if age is not None else "—", help="Elapsed time since the retrieval completed.")
    c[3].metric("Accepted / Expected", f"{run['accepted_cells']} / {run['expected_cells']}")
    st.code(f"run_id={run['run_id']}  kind={run.get('kind')}  code_revision={run.get('code_revision')}  "
            f"config_hash={str(run.get('config_hash'))[:12]}…", language="text")
    c = st.columns(4)
    for col, k in zip(c, ("rejected_cells", "inserted_cells", "changed_cells", "unchanged_cells")):
        col.metric(k, run[k])
    _checks_table(run_consistency(snap))

    with st.expander("Recent Runs and Attempts"):
        st.dataframe([{"run_id": h["run_id"], "kind": h["kind"], "status": h["status"], "Reference Time": _local(h["reference_hour"]),
                       "accepted": h["accepted_cells"], "rejected": h["rejected_cells"],
                       "attempts (failed run)": len(((h.get("error_details") or {}).get("attempt_metadata_paths")) or []),
                       "error": sanitize_text(_json(h["error_details"]))[:160] if h.get("error_details") else ""}
                      for h in snap["history"]], hide_index=True, use_container_width=True)
    st.subheader(f"Fetch Attempts for Run {run['run_id']}")
    attempts = attempts_report(snap, artifacts)
    if attempts["cities"]:
        st.caption("Counts and requested and returned coordinates by city, from manifest.cities.")
        st.dataframe([{"city_id": c["city_id"], "City": c["city_name"], "expected": c["expected_cells"],
                       "accepted": c["accepted_cells"], "rejected": c["rejected_cells"],
                       "Requested Coordinates": _json(c["requested_coordinates"]), "Returned Coordinates": _json(c["returned_coordinates"]),
                       "retrieved_at_utc": c["retrieved_at_utc"]} for c in attempts["cities"]],
                     hide_index=True, use_container_width=True)
    if attempts["rows"]:
        st.caption(f"Attempts ({len(attempts['rows'])}) · Sanitized failure reasons")
        st.dataframe([{k: r.get(k) for k in ("city", "attempt", "result", "response_status", "error_type",
                                             "retrieved_at_utc", "metadata_path", "read_error")}
                      for r in attempts["rows"]], hide_index=True, use_container_width=True)
    _checks_table(attempts["checks"])

    st.subheader(f"Quarantine for Run {run['run_id']}")
    q = quarantine_report(snap, artifacts)
    if q["records"]:
        st.caption(f"Source: {q['source']} · File: {q['path'] or '—'}")
        st.dataframe([{"error_code": k[0], "variable_id": k[1], "Count": v} for k, v in q["by_reason"].items()], hide_index=True)
        with st.expander(f"Records ({len(q['records'])})"):
            st.dataframe(q["records"], use_container_width=True)
    elif run["rejected_cells"] == 0:
        st.success("This run has zero quarantined cells.")
    _checks_table(q["checks"])

    st.subheader("Trace a Displayed Value to Source Data and SQL")
    cities = {cid: r.get("name") or str(cid) for cid, r in snap["cities"].items()}
    variables = sorted({(x["variable_id"], x["source_key"], x["unit"]) for x in snap["cells"]})
    a, b, d, e = st.columns([2, 2, 2, 1.4])
    city_id = a.selectbox("City", list(cities), format_func=cities.get)
    var = b.selectbox("Variable", variables, format_func=lambda v: f"{v[1]} ({v[2]})")
    times = sorted({x["valid_at"] for x in snap["cells"] if x["city_id"] == city_id and x["variable_id"] == var[0]})
    if not times:
        st.warning("No published cells are available for this selection. Check the quarantine records.")
        return
    valid_at = d.selectbox("Forecast Time (Saudi Arabia)", times, format_func=_local)
    kind = e.radio("Trace Type", ["Value", "moving_avg_3h"])
    fn = trace_view_cell if kind == "Value" else trace_moving_avg
    result = fn(city_id, var[0], valid_at, snap, artifacts, attempts)
    b07 = (_b07_trace("value" if kind == "Value" else "moving_avg", city_id, var[0], valid_at, run["run_id"],
                      artifacts.root) if run_mode == "production" else None)
    result = add_b07_check(result, b07)
    if result["status"] == "verified":
        st.success("Trace verified. All checks passed.")
    elif result["status"] == "incomplete":
        st.warning("Trace incomplete. T14 requires verification of every link.")
    else:
        st.error("Trace failed. See the checks below.")
    _checks_table(result["checks"])

    if result["kind"] == "value_cell" and "dataset" in result:
        ds = result["dataset"]
        l, r = st.columns(2)
        l.markdown("**Dataset — Forecast Request**")
        l.json({"raw_path": ds["raw_path"], "sha256": ds.get("raw_sha256_recomputed"),
                "retrieved_at_utc": ds.get("retrieved_at_utc"), "request": ds.get("request")})
        r.markdown("**Column / value**")
        r.json({"json_pointer": ds["json_pointer"], "raw_value": ds.get("raw_value"), "time_pointer": ds.get("time_pointer"),
                "db_value": result["cell"]["value"], "unit": result["cell"]["unit"]})
        l, r = st.columns(2)
        l.markdown("**Requested Coordinates (City Reference)**")
        l.json(ds.get("requested_coordinates") or {})
        r.markdown("**Returned Coordinates (Model Grid Cell)**")
        r.json(ds.get("returned_coordinates") or {})
        if "grid_distance_km" in ds:
            st.caption(f"Distance from the city to the model grid cell: {ds['grid_distance_km']} km (location context, DQ-02).")
        if result.get("geo_enrichment"):
            with st.expander("City Enrichment — Raw Geocoding Response"):
                g = result["geo_enrichment"]
                st.json({k: g.get(k) for k in ("geo_run_id", "geo_raw_path", "geo_retrieved_at_utc", "geo_run", "selected", "other_candidates")})
    elif result["kind"].startswith("derived"):
        st.markdown(f"**Window:** {result['window']['from_utc']} → {result['window']['to_utc']} · "
                    f"**Cells:** {result['count']}/3 · **Missing:** {result['missing_keys'] or 'None'} · "
                    f"**Recomputed:** {result['recomputed']} · **SQL View:** {result.get('view_value', '—')}")
        st.dataframe(result["inputs"], hide_index=True, use_container_width=True)

    if result.get("sql_evidence"):
        with st.expander("SQL for the Same Run and Snapshot"):
            st.code(result["sql_evidence"]["query"], language="sql")
            st.json(result["sql_evidence"]["row"] or {"row": "Unavailable"})
    with st.expander("SQL and Transformation (Column Lineage and Live View Definition)"):
        st.json({"view_column": result["sql"]["lineage_mapping"], "weather_values.value": result["sql"]["upstream_mapping"]})
        if result["sql"]["view_definition"]:
            st.code(result["sql"]["view_definition"], language="sql")
        st.caption(result["sql"]["live_filter"])

    name = f"trace_{run_mode}_{run['run_id']}_{city_id}_{var[0]}_{int(valid_at.timestamp())}.json"
    st.download_button("Download trace.json", json.dumps(result, ensure_ascii=False, indent=2, default=str),
                       file_name=name, mime="application/json")
