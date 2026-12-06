"""Pipeline tracking: record runs and API calls in DuckDB."""
from datetime import date, datetime

import duckdb
import pandas as pd

from src.config import DB_PATH, LATITUDE, LOCATION_NAME, LONGITUDE

VALID_FINAL_STATUSES = {"success", "failed"}


def get_connection() -> duckdb.DuckDBPyConnection:
    """Open the DuckDB database (created automatically if missing)."""
    return duckdb.connect(str(DB_PATH))


def init_tracking_tables() -> None:
    """Create the tracking tables if they don't exist yet (safe to run many times)."""
    with get_connection() as con:
        con.execute("CREATE SEQUENCE IF NOT EXISTS seq_run_id START 1")
        con.execute("CREATE SEQUENCE IF NOT EXISTS seq_call_id START 1")

        con.execute("""
            CREATE TABLE IF NOT EXISTS pipeline_runs (
                run_id        INTEGER DEFAULT nextval('seq_run_id') PRIMARY KEY,
                started_at    TIMESTAMP NOT NULL,
                ended_at      TIMESTAMP,
                status        VARCHAR NOT NULL,
                location_name VARCHAR NOT NULL,
                latitude      DOUBLE NOT NULL,
                longitude     DOUBLE NOT NULL,
                date_start    DATE NOT NULL,
                date_end      DATE NOT NULL,
                rows_written  INTEGER,
                error_message VARCHAR
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS api_calls (
                call_id       INTEGER DEFAULT nextval('seq_call_id') PRIMARY KEY,
                run_id        INTEGER NOT NULL,  -- refers to pipeline_runs.run_id
                called_at     TIMESTAMP NOT NULL,
                attempt       INTEGER NOT NULL,
                status_code   INTEGER,           -- NULL when no response (network error)
                duration_ms   INTEGER NOT NULL,
                success       BOOLEAN NOT NULL,
                error_message VARCHAR
            )
        """)


def start_run(date_start: date, date_end: date) -> int:
    """Insert a new run with status 'running' and return its id."""
    with get_connection() as con:
        row = con.execute(
            """
            INSERT INTO pipeline_runs
                (started_at, status, location_name, latitude, longitude, date_start, date_end)
            VALUES (?, 'running', ?, ?, ?, ?, ?)
            RETURNING run_id
            """,
            [datetime.now(), LOCATION_NAME, LATITUDE, LONGITUDE, date_start, date_end],
        ).fetchone()
    return row[0]


def finish_run(
    run_id: int,
    status: str,
    rows_written: int | None = None,
    error_message: str | None = None,
) -> None:
    """Close a run with its final status."""
    if status not in VALID_FINAL_STATUSES:
        raise ValueError(f"Invalid status '{status}', expected one of {VALID_FINAL_STATUSES}")

    with get_connection() as con:
        con.execute(
            """
            UPDATE pipeline_runs
            SET ended_at = ?, status = ?, rows_written = ?, error_message = ?
            WHERE run_id = ?
            """,
            [datetime.now(), status, rows_written, error_message, run_id],
        )


def record_api_call(
    run_id: int,
    attempt: int,
    status_code: int | None,
    duration_ms: int,
    success: bool,
    error_message: str | None = None,
) -> None:
    """Record one API attempt (successful or not)."""
    with get_connection() as con:
        con.execute(
            """
            INSERT INTO api_calls
                (run_id, called_at, attempt, status_code, duration_ms, success, error_message)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [run_id, datetime.now(), attempt, status_code, duration_ms, success, error_message],
        )


def list_runs() -> pd.DataFrame:
    """All runs, newest first, with their duration."""
    with get_connection() as con:
        return con.execute(
            """
            SELECT
                run_id,
                status,
                started_at,
                ended_at,
                date_diff('second', started_at, ended_at) AS duration_s,
                location_name,
                date_start,
                date_end,
                rows_written,
                error_message
            FROM pipeline_runs
            ORDER BY run_id DESC
            """
        ).df()


def list_api_calls(limit: int = 200) -> pd.DataFrame:
    """Latest API attempts, newest first."""
    with get_connection() as con:
        return con.execute(
            """
            SELECT call_id, run_id, called_at, attempt, status_code,
                   duration_ms, success, error_message
            FROM api_calls
            ORDER BY call_id DESC
            LIMIT ?
            """,
            [limit],
        ).df()