"""D03: Interactive Plotly dashboard with city/time filters and refresh."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.express as px
import streamlit as st

from weather_project.dashboard_data import (
    load_dashboard_snapshot,
    load_latest_published_run_id,
    DashboardReadError,
)

st.set_page_config(
    page_title="Saudi Weather Monitor",
    page_icon="🌤️",
    layout="wide",
)

st.title("🌤️ Saudi Weather Monitor")
st.caption("48-hour weather forecast | Saudi Arabia")

SAUDI_TZ = ZoneInfo("Asia/Riyadh")


@st.cache_data(ttl=30, show_spinner=False)
def cached_dashboard_snapshot(run_id):
    """Cache a consistent dashboard snapshot briefly, keyed by published run."""
    return load_dashboard_snapshot(expected_run_id=run_id)


def format_saudi_time(value):
    if value is None:
        return "Not available"

    timestamp = pd.to_datetime(value, utc=True)
    return timestamp.tz_convert(SAUDI_TZ).strftime("%Y-%m-%d %I:%M %p")


@st.fragment(run_every="20s")
def dashboard():
    try:
        # Always check the latest published run without caching its ID.
        latest_run_id = load_latest_published_run_id()

        if latest_run_id is None:
            snapshot = load_dashboard_snapshot()
        else:
            # A newly published run changes the cache key immediately.
            snapshot = cached_dashboard_snapshot(latest_run_id)

    except DashboardReadError as error:
        st.error(f"Database connection error: {error}")
        return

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

    weather = pd.DataFrame(snapshot["weather"])

    if weather.empty:
        st.info("No weather readings are available for this run.")
        return

    weather["valid_at"] = pd.to_datetime(
        weather["valid_at"], utc=True
    )
    weather["valid_at_saudi"] = weather["valid_at"].dt.tz_convert(
        SAUDI_TZ
    )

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

    if period != "All available data" and not filtered.empty:
        hours = 24 if period == "24 hours" else 48
        latest_time = filtered["valid_at"].max()
        start_time = latest_time - pd.Timedelta(hours=hours)

        filtered = filtered[
            filtered["valid_at"] >= start_time
        ]

    if filtered.empty:
        st.warning("No data matches the selected filters.")
        return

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

    st.divider()
    st.caption(
        f"Last dashboard refresh: "
        f"{datetime.now(SAUDI_TZ).strftime('%Y-%m-%d %I:%M:%S %p')} "
        f"| Run ID: {selected_run['run_id']}"
    )


dashboard()
