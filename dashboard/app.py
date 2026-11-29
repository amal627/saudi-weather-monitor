"""D03: Interactive Plotly dashboard with city/time filters and refresh."""

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.express as px
import streamlit as st

# D02 lives in <repo>/src; make `streamlit run dashboard/app.py` work without PYTHONPATH.
_SRC = Path(__file__).resolve().parents[1] / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from weather_project.dashboard_data import (  # noqa: E402
    DashboardReadError,
    load_dashboard_snapshot,
)
from heat import (  # noqa: E402  (D04)
    HeatContractError,
    build_heat_view,
    build_hourly_ranks,
    build_publication_coverage,
)
from heat_panel import (  # noqa: E402  (D04)
    VARIABLE_LABELS,
    render_heat_error,
    render_heat_panel,
    render_hourly_ranks,
    render_publication_coverage,
)

from quality_screen import render_quality_trace  # noqa: E402  (D05)

st.set_page_config(
    page_title="Saudi Weather Monitor",
    page_icon="🌤️",
    layout="wide",
)

st.title("🌤️ Saudi Weather Monitor")
st.caption("48-hour weather forecast | Saudi Arabia")

SAUDI_TZ = ZoneInfo("Asia/Riyadh")


PERIOD_HOURS = {"24 hours": 24, "48 hours": 48}

# Explicit opt-in: D03_TEST_MODE=1 reads the synthetic is_test runs (swm_test only).
# Without it the dashboard uses D02's load_dashboard_snapshot(), which excludes them.
TEST_MODE = os.getenv("D03_TEST_MODE") == "1"


def read_snapshot():
    if TEST_MODE:
        from d03_test_source import load_test_snapshot  # test path only

        return load_test_snapshot()
    return load_dashboard_snapshot()


@st.cache_data(ttl=30, show_spinner=False)
def prepare_weather(run_id, published_at, rows):
    """Build the frame once per published run; run_id/published_at are the cache key."""
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame["valid_at"] = pd.to_datetime(frame["valid_at"], utc=True)
    frame["valid_at_saudi"] = frame["valid_at"].dt.tz_convert(SAUDI_TZ)
    return frame


def apply_period(frame, latest_time, period):
    """Keep exactly N hourly readings: the window is (latest - N h, latest].

    With contiguous hourly data, 24 hours -> 24 readings per city/variable
    (the lower bound is exclusive; using >= would count both ends = 25).
    """
    hours = PERIOD_HOURS.get(period)
    if hours is None or frame.empty:
        return frame
    start_time = latest_time - pd.Timedelta(hours=hours)
    return frame[frame["valid_at"] > start_time]


def format_saudi_time(value):
    if value is None:
        return "Not available"

    timestamp = pd.to_datetime(value, utc=True)
    return timestamp.tz_convert(SAUDI_TZ).strftime("%Y-%m-%d %I:%M %p")


def show_heat_section(snapshot, selected_run):
    """D04: heat alert, coverage and freshness from the same D02 snapshot."""
    st.divider()
    summary = snapshot.get("city_summary")
    if summary is None:
        st.info("Heat summary is not provided by this snapshot source.")
        return
    try:
        view = build_heat_view(
            selected_run,
            summary,
            snapshot.get("weather") or [],
            datetime.now(timezone.utc),
        )
    except HeatContractError as error:
        render_heat_error(error)
        return
    render_heat_panel(view)

    st.divider()
    try:
        coverage = build_publication_coverage(selected_run, snapshot.get("weather") or [])
    except HeatContractError as error:
        render_heat_error(error)
    else:
        render_publication_coverage(coverage)

    st.divider()
    st.subheader("City Ranking by Hour")
    hourly = snapshot.get("hourly")
    if hourly is None:
        st.info("Hourly ranking is not provided by this snapshot source.")
        return
    col1, col2 = st.columns(2)
    variable_id = col1.selectbox(
        "Variable",
        options=list(VARIABLE_LABELS),
        format_func=lambda vid: VARIABLE_LABELS[vid][0],
        key="d04_rank_variable",
    )
    window = col2.radio(
        "Hours", options=["Next 24 hours", "All 48 hours"], horizontal=True,
        key="d04_rank_window",
    )
    try:
        hours = build_hourly_ranks(selected_run, hourly, variable_id)
    except HeatContractError as error:
        render_heat_error(error)
        return
    render_hourly_ranks(hours, variable_id, window == "Next 24 hours",
                        selected_run["reference_hour"])


@st.fragment(run_every="20s")
def dashboard():
    try:
        # D02 takes no arguments and reads one consistent snapshot per call.
        # A short DB poll every 20s is what makes a new run appear by itself.
        snapshot = read_snapshot()
    except DashboardReadError as error:
        st.error(f"Database connection error: {error}")
        return

    test_info = snapshot.get("test_mode")
    if test_info:
        st.warning(
            f"TEST MODE: synthetic is_test runs | "
            f"database: {test_info['database']} | user: {test_info['user']}"
        )

    selected_run = snapshot["selected_run"]

    if selected_run is None:
        st.warning("No published forecast is currently available.")
        st.info(
            "The dashboard is connected, but there is no published "
            "forecast data to display."
        )

        latest_attempt = snapshot["latest_attempt"]

        if latest_attempt:
            st.write("Latest attempt status:", latest_attempt["status"])

        return

    st.subheader("Latest Published Forecast")

    col1, col2, col3 = st.columns(3)

    col1.metric("Run ID", selected_run["run_id"])
    col2.metric("Status", selected_run["status"])
    col3.metric(
        "Published at",
        format_saudi_time(selected_run["published_at"]),
    )

    st.caption(
        f"Reference time (Saudi Arabia): "
        f"{format_saudi_time(selected_run['reference_hour'])}"
    )
    st.caption(
        f"Last dashboard refresh: "
        f"{datetime.now(SAUDI_TZ).strftime('%Y-%m-%d %I:%M:%S %p')} "
        f"| Run ID: {selected_run['run_id']}"
    )

    show_heat_section(snapshot, selected_run)

    weather = prepare_weather(
        str(selected_run["run_id"]),
        str(selected_run["published_at"]),
        snapshot["weather"],
    )

    if weather.empty:
        st.info("No weather readings are available for this run.")
        return

    st.divider()
    st.subheader("Forecast Filters")

    available_cities = sorted(
        weather["city_name"].dropna().unique().tolist()
    )

    selected_cities = st.multiselect(
        "Select cities",
        options=available_cities,
        default=available_cities,
    )

    period = st.selectbox(
        "Time period",
        options=["24 hours", "48 hours", "All available data"],
        index=1,
    )

    if not selected_cities:
        st.warning("Please select at least one city.")
        return

    filtered = weather[
        weather["city_name"].isin(selected_cities)
    ].copy()

    # Window end = latest reading of the whole run, not of the selected cities.
    filtered = apply_period(filtered, weather["valid_at"].max(), period)

    if filtered.empty:
        st.warning("No data matches the selected filters.")
        return

    counts = filtered.groupby(["city_name", "variable_name"]).size()
    st.caption(
        f"Readings per city/variable in this window: "
        f"{int(counts.min())}–{int(counts.max())}"
    )

    st.divider()
    st.subheader("Weather Forecast Charts")

    temperature = filtered[
        filtered["variable_name"] == "temperature_2m"
    ]

    humidity = filtered[
        filtered["variable_name"] == "relative_humidity_2m"
    ]

    chart1, chart2 = st.columns(2)

    with chart1:
        st.markdown("### 🌡️ Temperature")

        if temperature.empty:
            st.info("No temperature data for this selection.")
        else:
            fig_temp = px.line(
                temperature,
                x="valid_at_saudi",
                y="value",
                color="city_name",
                markers=True,
                labels={
                    "valid_at_saudi": "Time (Saudi Arabia)",
                    "value": "Temperature (°C)",
                    "city_name": "City",
                },
            )
            fig_temp.update_layout(
                hovermode="x unified",
                legend_title="City",
            )
            st.plotly_chart(fig_temp, use_container_width=True)

    with chart2:
        st.markdown("### 💧 Relative Humidity")

        if humidity.empty:
            st.info("No humidity data for this selection.")
        else:
            fig_humidity = px.line(
                humidity,
                x="valid_at_saudi",
                y="value",
                color="city_name",
                markers=True,
                labels={
                    "valid_at_saudi": "Time (Saudi Arabia)",
                    "value": "Relative Humidity (%)",
                    "city_name": "City",
                },
            )
            fig_humidity.update_layout(
                hovermode="x unified",
                legend_title="City",
            )
            st.plotly_chart(
                fig_humidity,
                use_container_width=True,
            )


tab_forecast, tab_quality = st.tabs(["Forecast", "Quality & Trace"])
with tab_forecast:
    dashboard()
with tab_quality:
    render_quality_trace("test" if TEST_MODE else "production")
