"""Analytical SQL queries on the Parquet files, with DuckDB."""
import duckdb
import pandas as pd

from src.config import API_PARAMETERS, END_DATE, RAW_DIR, START_DATE

PARQUET_GLOB = (RAW_DIR / "**" / "*.parquet").as_posix()
LIGHT_RAIN_THRESHOLD_MM = 1.0
MODERATE_RAIN_THRESHOLD_MM = 10.0
HEAVY_RAIN_THRESHOLD_MM = 30.0
INTENSE_RAIN_THRESHOLD_MM = 50.0
VALUE_COLUMNS = list(API_PARAMETERS.values())


def get_connection() -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB with a 'daily_weather' view over the Parquet files.

    Separate from pipeline.duckdb, so reading data never locks the tracking database.
    """
    if not any(RAW_DIR.rglob("*.parquet")):
        raise FileNotFoundError("No Parquet files yet. Run: python -m src.ingest")

    con = duckdb.connect()  # no path = in-memory database
    con.execute(f"""
        CREATE VIEW daily_weather AS
        SELECT * FROM read_parquet('{PARQUET_GLOB}', hive_partitioning = true)
    """)
    return con


def year_filter(year: int | None) -> tuple[str, list]:
    """SQL WHERE clause and its parameters: one year, or every year when None."""
    if year is None:
        return "", []
    return "WHERE year = ?", [year]


def available_years(con: duckdb.DuckDBPyConnection) -> list[int]:
    """Years present in the data, oldest first."""
    rows = con.execute("SELECT DISTINCT year FROM daily_weather ORDER BY year").fetchall()
    return [int(row[0]) for row in rows]


def monthly_summary(con: duckdb.DuckDBPyConnection, year: int | None = None) -> pd.DataFrame:
    """Rain and temperature per month (one year, or all years when None)."""
    where, where_params = year_filter(year)
    return con.execute(
        f"""
        SELECT
            year,
            month,
            ROUND(SUM(precipitation_mm), 1)                AS total_rain_mm,
            COUNT(*) FILTER (WHERE precipitation_mm >= ?)  AS light_rain_days,
            COUNT(*) FILTER (WHERE precipitation_mm >= ?)  AS moderate_rain_days,
            COUNT(*) FILTER (WHERE precipitation_mm >= ?)  AS heavy_rain_days,
            COUNT(*) FILTER (WHERE precipitation_mm >= ?)  AS intense_rain_days,
            ROUND(AVG(temp_mean_c), 1)                     AS avg_temp_c,
            ROUND(MAX(temp_max_c), 1)                      AS max_temp_c,
            ROUND(MIN(temp_min_c), 1)                      AS min_temp_c,
            ROUND(AVG(relative_humidity_pct), 1)           AS avg_humidity_pct,
            ROUND(AVG(soil_wetness_root_frac), 3)          AS avg_soil_wetness_frac
        FROM daily_weather
        {where}
        GROUP BY year, month
        ORDER BY year, month
        """,
        [LIGHT_RAIN_THRESHOLD_MM, MODERATE_RAIN_THRESHOLD_MM, HEAVY_RAIN_THRESHOLD_MM, INTENSE_RAIN_THRESHOLD_MM] + where_params,
    ).df()


def yearly_comparison(con: duckdb.DuckDBPyConnection, year: int | None = None) -> pd.DataFrame:
    """One line per year: totals, averages and the hottest / wettest day."""
    where, where_params = year_filter(year)
    return con.execute(
        f"""
        SELECT
            year,
            ROUND(SUM(precipitation_mm), 1)                AS total_rain_mm,
            COUNT(*) FILTER (WHERE precipitation_mm >= ?)  AS light_rain_days,
            COUNT(*) FILTER (WHERE precipitation_mm >= ?)  AS moderate_rain_days,
            COUNT(*) FILTER (WHERE precipitation_mm >= ?)  AS heavy_rain_days,
            COUNT(*) FILTER (WHERE precipitation_mm >= ?)  AS intense_rain_days,
            ROUND(AVG(temp_mean_c), 1)                     AS avg_temp_c,
            arg_max(date, temp_max_c)                      AS hottest_day,
            ROUND(MAX(temp_max_c), 1)                      AS hottest_temp_c,
            arg_max(date, precipitation_mm)                AS wettest_day,
            ROUND(MAX(precipitation_mm), 1)                AS wettest_rain_mm
        FROM daily_weather
        {where}
        GROUP BY year
        ORDER BY year
        """,
        [LIGHT_RAIN_THRESHOLD_MM, MODERATE_RAIN_THRESHOLD_MM, HEAVY_RAIN_THRESHOLD_MM, INTENSE_RAIN_THRESHOLD_MM] + where_params,
    ).df()


def rainiest_days(
    con: duckdb.DuckDBPyConnection, limit: int = 10, year: int | None = None
) -> pd.DataFrame:
    """Top N days with the most rain."""
    where, where_params = year_filter(year)
    return con.execute(
        f"""
        SELECT date, precipitation_mm, temp_mean_c, relative_humidity_pct
        FROM daily_weather
        {where}
        ORDER BY precipitation_mm DESC NULLS LAST
        LIMIT ?
        """,
        where_params + [limit],
    ).df()


def missing_dates(con: duckdb.DuckDBPyConnection, year: int | None = None) -> pd.DataFrame:
    """Dates in the expected period (START_DATE -> END_DATE) that have no row in the data."""
    where, where_params = year_filter(year)
    return con.execute(
        f"""
        WITH expected AS (
            SELECT CAST(d AS DATE) AS date, year(d) AS year
            FROM generate_series(CAST(? AS DATE), CAST(? AS DATE), INTERVAL 1 DAY) AS t(d)
        ),
        expected_in_scope AS (
            SELECT date FROM expected {where}
        )
        SELECT e.date
        FROM expected_in_scope AS e
        LEFT JOIN daily_weather AS w ON w.date = e.date
        WHERE w.date IS NULL
        ORDER BY e.date
        """,
        [START_DATE, END_DATE] + where_params,
    ).df()


def null_counts(con: duckdb.DuckDBPyConnection, year: int | None = None) -> pd.DataFrame:
    """Number of NULL values per measure column (the old -999)."""
    where, where_params = year_filter(year)
    # Column names come from our own config, not from user input: f-string is safe here
    checks = ",\n".join(f"COUNT(*) - COUNT({col}) AS {col}" for col in VALUE_COLUMNS)
    return con.execute(
        f"SELECT COUNT(*) AS total_rows,\n{checks}\nFROM daily_weather\n{where}",
        where_params,
    ).df()


def daily_series(con: duckdb.DuckDBPyConnection, year: int | None = None) -> pd.DataFrame:
    """One row per day, for time-series charts."""
    where, where_params = year_filter(year)
    return con.execute(
        f"""
        SELECT
            date, temp_min_c, temp_mean_c, temp_max_c, precipitation_mm,
            relative_humidity_pct, soil_wetness_root_frac
        FROM daily_weather
        {where}
        ORDER BY date
        """,
        where_params,
    ).df()


if __name__ == "__main__":
    import pandas as pd

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)

    con = get_connection()

    print("\n=== Monthly summary ===")
    print(monthly_summary(con).to_string(index=False))

    print("\n=== Yearly comparison ===")
    print(yearly_comparison(con).to_string(index=False))

    print("\n=== Top 10 rainiest days ===")
    print(rainiest_days(con).to_string(index=False))

    print("\n=== Data quality: missing dates ===")
    gaps = missing_dates(con)
    print("None, the period is complete" if gaps.empty else gaps.to_string(index=False))

    print("\n=== Data quality: NULL values per column ===")
    print(null_counts(con).to_string(index=False))