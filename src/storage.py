"""Storage: upsert daily weather into Parquet files partitioned by location/year/month."""
import os
import re
from pathlib import Path

import pandas as pd

from src.config import RAW_DIR
from src.logger import get_logger

logger = get_logger("storage")

PARQUET_FILE_NAME = "data.parquet"


def slugify(name: str) -> str:
    """'Mahanoro' -> 'mahanoro', 'Fénérive Est' -> 'f_n_rive_est' (safe folder name)."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def partition_path(location_name: str, year: int, month: int) -> Path:
    """Path of the Parquet file for one location and one month."""
    return (
        RAW_DIR
        / f"location={slugify(location_name)}"
        / f"year={year}"
        / f"month={month:02d}"
        / PARQUET_FILE_NAME
    )


def write_atomic(df: pd.DataFrame, path: Path) -> None:
    """Write to a temp file first, then swap it in: never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".parquet.tmp")
    df.to_parquet(tmp_path, index=False)
    os.replace(tmp_path, path)


def upsert_daily_weather(df: pd.DataFrame, run_id: int) -> int:
    """Merge new rows into their month partitions. Re-running never creates duplicates.

    Returns the number of rows written (new or updated).
    """
    if df.empty:
        logger.warning("run=%d | Nothing to write, DataFrame is empty", run_id)
        return 0

    dates = pd.to_datetime(df["date"])
    groups = df.groupby([df["location_name"], dates.dt.year, dates.dt.month])

    for (location_name, year, month), new_rows in groups:
        path = partition_path(location_name, year, month)

        if path.exists():
            existing = pd.read_parquet(path)
            merged = pd.concat([existing, new_rows], ignore_index=True)
            # Same date twice -> keep the last one, i.e. the row we just fetched
            merged = merged.drop_duplicates(subset="date", keep="last")
        else:
            merged = new_rows

        merged = merged.sort_values("date").reset_index(drop=True)
        write_atomic(merged, path)

        logger.info(
            "run=%d | %s: %d rows upserted, %d rows in partition",
            run_id, path.parent.relative_to(RAW_DIR), len(new_rows), len(merged),
        )

    return len(df)