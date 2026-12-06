"""Turn the raw NASA POWER JSON into a clean daily DataFrame."""
from datetime import date, datetime

import pandas as pd

from src.config import API_FILL_VALUE, API_PARAMETERS, LATITUDE, LOCATION_NAME, LONGITUDE
from src.logger import get_logger

logger = get_logger("transform")

VALUE_COLUMNS = list(API_PARAMETERS.values())


class TransformError(Exception):
    """Raised when the API response doesn't look like what we expect."""


def to_daily_dataframe(raw: dict, start: date, end: date, run_id: int) -> pd.DataFrame:
    """Convert the raw API JSON into one row per day, with clean column names."""
    # 1. Extract the data block, fail clearly if the structure changed
    try:
        parameters = raw["properties"]["parameter"]
    except KeyError as exc:
        raise TransformError(f"Unexpected API response, missing key: {exc}") from exc

    missing = set(API_PARAMETERS) - set(parameters)
    if missing:
        raise TransformError(f"Missing parameters in API response: {sorted(missing)}")

    # 2. {"T2M": {"20240101": 26.45, ...}, ...} -> rows = dates, columns = parameters
    df = pd.DataFrame(parameters)
    df = df[list(API_PARAMETERS)].rename(columns=API_PARAMETERS)

    # 3. Turn "20240101" strings into real dates
    df.index = pd.to_datetime(df.index, format="%Y%m%d").date
    df.index.name = "date"
    df = df.reset_index().sort_values("date").reset_index(drop=True)

    # 4. NASA uses -999 for missing values: replace with NULL (NaN)
    is_missing = df[VALUE_COLUMNS] == API_FILL_VALUE
    missing_count = int(is_missing.sum().sum())
    if missing_count:
        logger.warning(
            "run=%d | %d missing values (%s) replaced by NULL",
            run_id, missing_count, API_FILL_VALUE,
        )
        
    # same as df[VALUE_COLUMNS] = df[VALUE_COLUMNS].replace(-999, np.nan)
    df[VALUE_COLUMNS] = df[VALUE_COLUMNS].mask(is_missing)

    # 5. Quality checks
    expected_days = (end - start).days + 1
    if len(df) != expected_days:
        raise TransformError(f"Expected {expected_days} days, got {len(df)}")
    if df["date"].duplicated().any():
        raise TransformError("Duplicate dates in API response")

    # 6. Lineage columns: where and when each row comes from
    df["location_name"] = LOCATION_NAME
    df["latitude"] = LATITUDE
    df["longitude"] = LONGITUDE
    df["run_id"] = run_id
    df["ingested_at"] = datetime.now()

    logger.info("run=%d | Transformed %d days, %d missing values", run_id, len(df), missing_count)
    return df