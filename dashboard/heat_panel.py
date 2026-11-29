"""D04 - Streamlit rendering of the heat, coverage and freshness section.

Renders a HeatView only: no database reads and no weather API requests.
English labels to match D03's app.py.
"""
from __future__ import annotations

from datetime import timedelta

import plotly.graph_objects as go
import streamlit as st

from heat import (
    CITY_COUNT, COMPLETE, DELAYED, EXPECTED_CITY_IDS, EXPECTED_HOURS, FRESH, INCOMPLETE,
    NO_DATA, NO_THRESHOLD, STALE, HeatView, HourRank, PublicationCoverage, format_age,
    to_display_time,
)

STATUS_LABEL = {
    COMPLETE: "Complete",
    INCOMPLETE: "Incomplete",
    NO_DATA: "No data",
    NO_THRESHOLD: "No threshold",
}
FRESHNESS_LABEL = {FRESH: "Fresh", DELAYED: "Delayed", STALE: "Stale"}
DISCLAIMER = (
    "The threshold is an adjustable educational project indicator, not an official "
    "warning or a health limit. Values are model forecasts, not station measurements."
)


def render_heat_error(error: Exception) -> None:
    st.error("Heat summary cannot be shown: the data does not match the D04 contract.")
    st.code(str(error))


def render_heat_panel(view: HeatView) -> None:
    st.subheader("Heat Alert — Next 24 Hours")
    threshold = "not available" if view.threshold_c is None else f"above {view.threshold_c:g} °C"
    st.caption(
        f"Window: after {to_display_time(view.window_start_exclusive)} up to and including "
        f"{to_display_time(view.window_end_inclusive)} (Saudi Arabia) | Threshold: {threshold} "
        f"(from this run's settings) | Run ID: {view.run_id}"
    )
    _status_row(view)
    _alert(view)
    _table(view)
    _chart(view)
    for warning in view.warnings:
        st.warning(warning)
    st.caption(DISCLAIMER)


def _status_row(view: HeatView) -> None:
    complete = sum(c.coverage_status == COMPLETE for c in view.cities)
    col1, col2, col3 = st.columns(3)
    col1.metric("Cities with full coverage", f"{complete}/{len(view.cities)}")
    col2.metric("Last retrieval", to_display_time(view.last_retrieved_utc))
    col3.metric("Freshness", FRESHNESS_LABEL[view.freshness_status],
                delta=f"{format_age(view.freshness_age)} ago", delta_color="off")
    if view.freshness_status != FRESH:
        st.warning("The last retrieval is older than the hourly cycle expects. The dashboard "
                   "keeps the last successful publication; freshness is our retrieval time, "
                   "not the model issue time.")
    if view.run_status == "published_with_quarantine":
        st.info("This publication has quarantined cells. Coverage here counts temperature "
                "only; missing humidity does not change the heat result.")


def _alert(view: HeatView) -> None:
    if view.threshold_c is None:
        st.error("No threshold is stored for this run, so heat hours are not computed.")
        return
    alerts = view.alert_cities
    if alerts:
        st.warning("Project heat alert: " + " | ".join(
            f"{c.city_name}: {c.hot_hours} h, first at {to_display_time(c.first_exceedance_utc)}"
            for c in alerts))
    elif view.all_complete:
        st.success("No hour above the threshold in any of the four cities in this window.")
    else:
        st.info("No full answer yet: some cities are missing readings, so their hours "
                "are shown as not available (never as 0).")
    partial = [c.city_name for c in view.cities if c.partial_exceeds]
    if partial:
        st.info("Partial result: an available reading is above the threshold for "
                + ", ".join(partial) + ", but the full count needs all 24 readings.")


def _table(view: HeatView) -> None:
    rows = []
    for c in view.cities:
        maximum = "—" if c.max_available_c is None else f"{c.max_available_c:.1f} °C"
        if c.max_is_partial and c.max_available_c is not None:
            maximum += " (partial)"
        if c.coverage_status != COMPLETE:
            first = "Not available"
        else:
            first = to_display_time(c.first_exceedance_utc) if c.hot_hours else "None"
        rows.append({
            "Rank": str(c.rank) if view.rank_available else "—",
            "City": c.city_name,
            "Hours above threshold": (f"{c.hot_hours}/{EXPECTED_HOURS}"
                                      if c.hot_hours is not None else "Not available"),
            "First exceedance": first,
            "Max temperature": maximum,
            "Coverage": c.coverage_label,
            "Status": STATUS_LABEL[c.coverage_status],
        })
    st.dataframe(rows, hide_index=True, use_container_width=True)
    if not view.rank_available:
        st.caption("Ranking is shown only when all four cities have full coverage.")


def _chart(view: HeatView) -> None:
    fig = go.Figure(go.Bar(
        x=[c.city_name for c in view.cities],
        y=[c.hot_hours for c in view.cities],
        text=[str(c.hot_hours) if c.hot_hours is not None else "incomplete" for c in view.cities],
        textposition="outside",
    ))
    fig.update_layout(
        title="Hours above threshold per city (no bar when coverage is incomplete)",
        yaxis={"title": "Hours", "range": [0, EXPECTED_HOURS + 2]},
        height=320, margin={"t": 50, "b": 30},
    )
    st.plotly_chart(fig, use_container_width=True)


VARIABLE_LABELS = {
    1: ("Temperature", "°C"),
    2: ("Relative humidity", "%"),
    3: ("Apparent temperature", "°C"),
}
_DAY = timedelta(hours=24)
CITY_ORDER = {104515: "Makkah", 105343: "Jeddah", 108410: "Riyadh", 110336: "Dammam"}


def render_publication_coverage(coverage: PublicationCoverage) -> None:
    st.subheader("Publication Coverage")
    col1, col2, col3 = st.columns(3)
    expected = "—" if coverage.expected_cells is None else str(coverage.expected_cells)
    col1.metric("Cells in this publication", f"{coverage.snapshot_cells}/{expected}")
    col2.metric("Quarantined cells", "—" if coverage.rejected_cells is None
                else str(coverage.rejected_cells))
    col3.metric("Run status", coverage.status)
    rows = []
    for v in coverage.variables:
        label, _ = VARIABLE_LABELS[v.variable_id]
        rows.append({
            "Variable": label,
            "Cells": f"{v.cells}/{v.expected}",
            "Missing cells (city, Saudi time)": ", ".join(
                f"{city} {to_display_time(at)}" for city, at in v.missing) or "None",
        })
    st.dataframe(rows, hide_index=True, use_container_width=True)
    st.caption("A missing cell was rejected by validation and is not filled with an older "
               "value. The rejection reason and JSON pointer are on the quality screen (D05).")
    for warning in coverage.warnings:
        st.warning(warning)


def render_hourly_ranks(hours: tuple[HourRank, ...], variable_id: int, next_24h_only: bool,
                        reference_hour) -> None:
    label, unit = VARIABLE_LABELS[variable_id]
    shown = [h for h in hours
             if not next_24h_only or reference_hour < h.valid_at <= reference_hour + _DAY]
    complete = sum(h.complete for h in shown)
    st.caption(f"{label}: rank shown for {complete} of {len(shown)} hours. "
               f"Rank is hidden when fewer than {CITY_COUNT} cities have a reading that hour. "
               "1 = highest value; equal values share a rank.")
    rows = []
    for h in shown:
        row = {"Time (Saudi Arabia)": to_display_time(h.valid_at),
               "Cities": f"{h.cities_present}/{CITY_COUNT}"}
        for city_id in EXPECTED_CITY_IDS:
            name = CITY_ORDER[city_id]
            if city_id not in h.values:
                row[name] = "missing"
            else:
                rank = h.ranks.get(city_id)
                row[name] = f"{rank if rank is not None else '—'} ({h.values[city_id]:g} {unit})"
        rows.append(row)
    st.dataframe(rows, hide_index=True, use_container_width=True)

