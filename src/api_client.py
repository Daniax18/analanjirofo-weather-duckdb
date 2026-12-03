"""Client for the NASA POWER daily API, with retries, logging and tracking."""
import time
from datetime import date

import requests

from src.config import (
    API_BACKOFF_SECONDS,
    API_BASE_URL,
    API_COMMUNITY,
    API_MAX_ATTEMPTS,
    API_PARAMETERS,
    API_TIMEOUT_SECONDS,
    LATITUDE,
    LOCATION_NAME,
    LONGITUDE,
)
from src.logger import get_logger
from src.tracking import record_api_call

logger = get_logger("api_client")

# Server-side or rate-limit errors: worth retrying
RETRYABLE_STATUS_CODES = {404, 429, 500, 502, 503, 504}


class ApiError(Exception):
    """Raised when the NASA POWER API call fails for good."""


def build_params(start: date, end: date) -> dict:
    """Build the query parameters expected by NASA POWER."""
    return {
        "parameters": ",".join(API_PARAMETERS.keys()),
        "community": API_COMMUNITY,
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "start": start.strftime("%Y%m%d"),  # NASA wants YYYYMMDD
        "end": end.strftime("%Y%m%d"),
        "format": "JSON",
    }


def fetch_daily_weather(start: date, end: date, run_id: int) -> dict:
    """Call NASA POWER and return the raw JSON.

    Retries on temporary failures. Every attempt is logged and recorded in api_calls.
    """
    params = build_params(start, end)
    logger.info(
        "run=%d | Fetching %s (lat=%s, lon=%s) from %s to %s",
        run_id, LOCATION_NAME, LATITUDE, LONGITUDE, start, end,
    )

    for attempt in range(1, API_MAX_ATTEMPTS + 1):
        started = time.perf_counter()

        try:
            response = requests.get(API_BASE_URL, params=params, timeout=API_TIMEOUT_SECONDS)
        except (requests.Timeout, requests.ConnectionError) as exc:
            # Network problem: no response at all, retryable
            duration_ms = int((time.perf_counter() - started) * 1000)
            error = type(exc).__name__
            logger.warning(
                "run=%d | Attempt %d/%d failed: %s (%d ms)",
                run_id, attempt, API_MAX_ATTEMPTS, error, duration_ms,
            )
            record_api_call(run_id, attempt, None, duration_ms, False, error)
        else:
            duration_ms = int((time.perf_counter() - started) * 1000)

            if response.status_code == 200:
                logger.info(
                    "run=%d | Attempt %d/%d succeeded (%d ms)",
                    run_id, attempt, API_MAX_ATTEMPTS, duration_ms,
                )
                record_api_call(run_id, attempt, 200, duration_ms, True)
                return response.json()

            error = f"HTTP {response.status_code}: {response.text[:300]}"
            record_api_call(run_id, attempt, response.status_code, duration_ms, False, error)

            if response.status_code not in RETRYABLE_STATUS_CODES:
                # Our request is wrong (4xx): retrying won't help, stop now
                logger.error("run=%d | Attempt %d/%d failed: %s", run_id, attempt, API_MAX_ATTEMPTS, error)
                raise ApiError(error)

            logger.warning(
                "run=%d | Attempt %d/%d failed with HTTP %d (%d ms)",
                run_id, attempt, API_MAX_ATTEMPTS, response.status_code, duration_ms,
            )

        # Exponential backoff before the next attempt: 2s, 4s, 8s...
        if attempt < API_MAX_ATTEMPTS:
            wait_seconds = API_BACKOFF_SECONDS * 2 ** (attempt - 1)
            logger.info("run=%d | Retrying in %d s...", run_id, wait_seconds)
            time.sleep(wait_seconds)

    raise ApiError(f"All {API_MAX_ATTEMPTS} attempts failed")