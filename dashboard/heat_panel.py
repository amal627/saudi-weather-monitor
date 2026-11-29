"""D04 - Streamlit rendering of the heat, coverage and freshness section.

Renders a HeatView only: no database reads and no weather API requests.
English labels to match D03's app.py.
"""
from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from heat import (
    COMPLETE, DELAYED, EXPECTED_HOURS, FRESH, INCOMPLETE, NO_DATA, NO_THRESHOLD, STALE,
    HeatView, format_age, to_display_time,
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
