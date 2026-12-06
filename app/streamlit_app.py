"""Streamlit UI: weather dashboard, data quality and pipeline monitoring."""
import sys
from pathlib import Path

# Make 'src' importable when running: streamlit run app/streamlit_app.py
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import altair as alt
import duckdb
import streamlit as st

from src import query, tracking
from src.config import END_DATE, LOCATION_NAME, START_DATE
from src.ingest import run_pipeline

st.set_page_config(page_title=f"{LOCATION_NAME} weather", page_icon="🌧️", layout="wide")

LOCK_ERROR_MESSAGE = (
    "The tracking database is locked by another program (DBeaver?). "
    "Disconnect it, then refresh the page."
)


# ---------- Data loading ----------

@st.cache_data(ttl=300)
def load_weather_data() -> dict:
    """Run all analytical queries once, cached for 5 minutes."""
    con = query.get_connection()
    try:
        return {
            "monthly": query.monthly_summary(con),
            "yearly": query.yearly_comparison(con),
            "rainiest": query.rainiest_days(con),
            "daily": query.daily_series(con),
            "missing": query.missing_dates(con),
            "nulls": query.null_counts(con),
        }
    finally:
        con.close()


def load_monitoring_data():
    """Not cached: monitoring must always be fresh."""
    tracking.init_tracking_tables()
    return tracking.list_runs(), tracking.list_api_calls()


# ---------- Sidebar: run the pipeline ----------

with st.sidebar:
    st.header("Run ingestion")
    start = st.date_input("Start date", START_DATE)
    end = st.date_input("End date", END_DATE)

    dates_are_valid = start <= end
    if not dates_are_valid:
        st.error("Start date must be on or before end date.")

    if st.button("Run ingestion", type="primary", disabled=not dates_are_valid):
        try:
            with st.spinner(f"Fetching {start} → {end} from NASA POWER..."):
                result = run_pipeline(start, end)
        except duckdb.IOException:
            st.error(LOCK_ERROR_MESSAGE)
        else:
            st.cache_data.clear()  # new data: forget cached query results
            if result.status == "success":
                st.success(f"Run {result.run_id}: {result.rows_written} rows written")
            else:
                st.error(f"Run {result.run_id} failed: {result.error_message}")

    st.caption("Re-running the same period never creates duplicates (idempotent pipeline).")


# ---------- Main page ----------

st.title(f"🌧️ {LOCATION_NAME} weather")
st.caption("Source: NASA POWER daily API · Stored as Parquet · Queried with DuckDB")

try:
    data = load_weather_data()
except FileNotFoundError:
    data = None

tab_weather, tab_quality, tab_monitoring = st.tabs(["Weather", "Data quality", "Pipeline monitoring"])

# --- Tab 1: weather ---
with tab_weather:
    if data is None:
        st.info("No data yet. Use **Run ingestion** in the sidebar.")
    else:
        # Key figures, one column per year
        yearly = data["yearly"]
        for column, row in zip(st.columns(len(yearly)), yearly.itertuples()):
            with column:
                st.subheader(str(row.year))
                st.metric("Total rain", f"{row.total_rain_mm:,.0f} mm")
                st.metric(
                    f"Rainy days (≥ {query.LIGHT_RAIN_THRESHOLD_MM:g} mm)",
                    int(row.light_rain_days),
                )
                st.caption(
                    f"≥ {query.MODERATE_RAIN_THRESHOLD_MM:g} mm: {row.moderate_rain_days} · "
                    f"≥ {query.HEAVY_RAIN_THRESHOLD_MM:g} mm: {row.heavy_rain_days} · "
                    f"≥ {query.INTENSE_RAIN_THRESHOLD_MM:g} mm: {row.intense_rain_days}"
                )
                st.metric("Average temperature", f"{row.avg_temp_c} °C")
                st.caption(f"Wettest day: {row.wettest_day} ({row.wettest_rain_mm} mm)")

        monthly = data["monthly"].copy()
        monthly["period"] = (
            monthly["year"].astype(str) + "-" + monthly["month"].astype(str).str.zfill(2)
        )

        st.subheader("Monthly rainfall (mm)")
        st.bar_chart(monthly, x="period", y="total_rain_mm", color="#1f77b4")

        # Days per month above each threshold (bars, left axis)
        # + GWETROOT monthly average soil wetness (line, right axis: 0–1 scale)
        st.subheader("Rainy days per month by intensity & root zone soil wetness")
        intensity_labels = {
            "moderate_rain_days": f"Moderate (≥ {query.MODERATE_RAIN_THRESHOLD_MM:g} mm)",
            "heavy_rain_days": f"Heavy (≥ {query.HEAVY_RAIN_THRESHOLD_MM:g} mm)",
            "intense_rain_days": f"Intense (≥ {query.INTENSE_RAIN_THRESHOLD_MM:g} mm)",
        }
        intensity_long = (
            monthly[["period", *intensity_labels]]
            .rename(columns=intensity_labels)
            .melt(id_vars="period", var_name="intensity", value_name="days")
        )
        x_axis = alt.X("period:N", title="Month", sort=None)

        bars = (
            alt.Chart(intensity_long)
            .mark_bar()
            .encode(
                x=x_axis,
                xOffset=alt.XOffset("intensity:N", sort=list(intensity_labels.values())),
                y=alt.Y("days:Q", title="Rainy days"),
                color=alt.Color(
                    "intensity:N",
                    title=None,
                    sort=list(intensity_labels.values()),
                    scale=alt.Scale(
                        domain=list(intensity_labels.values()),
                        range=["#2ca02c", "#ff7f0e", "#d62728"],
                    ),
                    legend=alt.Legend(orient="top"),
                ),
                tooltip=["period", "intensity", "days"],
            )
        )
        soil_line = (
            alt.Chart(monthly)
            .mark_line(point=True, color="#8c564b", strokeWidth=2)
            .encode(
                x=x_axis,
                y=alt.Y(
                    "avg_soil_wetness_frac:Q",
                    title="Root zone soil wetness (0–1)",
                    scale=alt.Scale(domain=[0, 1]),
                    axis=alt.Axis(orient="right", titleColor="#8c564b"),
                ),
                tooltip=[
                    "period",
                    alt.Tooltip("avg_soil_wetness_frac:Q", title="Soil wetness", format=".3f"),
                ],
            )
        )
        st.altair_chart(
            alt.layer(bars, soil_line).resolve_scale(y="independent"),
            width="stretch",
        )

        st.subheader("Daily temperature (°C)")
        st.line_chart(data["daily"], x="date", y=["temp_min_c", "temp_mean_c", "temp_max_c"])

        st.subheader("Top 10 rainiest days")
        st.dataframe(data["rainiest"], hide_index=True)

        with st.expander("Monthly summary table"):
            st.dataframe(monthly.drop(columns="period"), hide_index=True)

# --- Tab 2: data quality ---
with tab_quality:
    if data is None:
        st.info("No data yet.")
    else:
        missing, nulls = data["missing"], data["nulls"]

        col1, col2 = st.columns(2)
        col1.metric("Rows stored", int(nulls["total_rows"].iloc[0]))
        col2.metric("Missing dates", len(missing))

        if missing.empty:
            st.success(f"No missing dates between {START_DATE} and {END_DATE}.")
        else:
            st.warning("Some dates are missing:")
            st.dataframe(missing, hide_index=True)

        st.subheader("NULL values per column (NASA -999)")
        null_table = nulls.drop(columns="total_rows").T.rename(columns={0: "null_count"})
        st.dataframe(null_table)

# --- Tab 3: pipeline monitoring ---
with tab_monitoring:
    try:
        runs, calls = load_monitoring_data()
    except duckdb.IOException:
        st.error(LOCK_ERROR_MESSAGE)
    else:
        if runs.empty:
            st.info("No runs yet.")
        else:
            success_count = int((runs["status"] == "success").sum())
            failed_count = int((runs["status"] == "failed").sum())
            stuck_count = int((runs["status"] == "running").sum())
            last_run = runs.iloc[0]

            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Total runs", len(runs))
            col2.metric("Success rate", f"{success_count / len(runs):.0%}")
            col3.metric("Failed runs", failed_count)
            col4.metric("Last run", f"#{last_run.run_id} {last_run.status}")

            if stuck_count:
                st.warning(f"{stuck_count} run(s) stuck in 'running': the process was killed mid-run.")

            st.subheader("Runs")
            only_failed = st.checkbox("Show failed runs only")
            shown_runs = runs[runs["status"] == "failed"] if only_failed else runs
            st.dataframe(shown_runs, hide_index=True)

            st.subheader("API calls (latest 200)")
            failed_calls = calls[~calls["success"]]
            st.caption(f"{len(failed_calls)} failed attempts out of {len(calls)}")
            st.dataframe(calls, hide_index=True)