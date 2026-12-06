"""Pipeline orchestrator: one run = fetch -> transform -> store, fully tracked."""
import argparse
import sys
from dataclasses import dataclass
from datetime import date

from src import tracking
from src.api_client import fetch_daily_weather
from src.config import END_DATE, START_DATE
from src.logger import get_logger
from src.storage import upsert_daily_weather
from src.transform import to_daily_dataframe

logger = get_logger("ingest")


@dataclass
class RunResult:
    """What a run returns to its caller (terminal or Streamlit)."""
    run_id: int
    status: str  # "success" or "failed"
    rows_written: int
    error_message: str | None = None


def run_pipeline(start: date = START_DATE, end: date = END_DATE) -> RunResult:
    """Run the full pipeline for one period. Never leaves a run stuck in 'running'."""
    if start > end:
        raise ValueError(f"start ({start}) must be on or before end ({end})")

    tracking.init_tracking_tables()
    run_id = tracking.start_run(start, end)
    logger.info("run=%d | Pipeline started for %s -> %s", run_id, start, end)

    try:
        raw = fetch_daily_weather(start, end, run_id)
        df = to_daily_dataframe(raw, start, end, run_id)
        rows = upsert_daily_weather(df, run_id)
    except Exception as exc:
        # Top-level safety net: whatever went wrong, record it and close the run
        error = f"{type(exc).__name__}: {exc}"
        logger.exception("run=%d | Pipeline failed: %s", run_id, error)
        tracking.finish_run(run_id, "failed", error_message=error[:1000])
        return RunResult(run_id, "failed", 0, error)

    tracking.finish_run(run_id, "success", rows_written=rows)
    logger.info("run=%d | Pipeline succeeded: %d rows written", run_id, rows)
    return RunResult(run_id, "success", rows)


def main() -> int:
    """Command-line entry point. Returns the process exit code."""
    parser = argparse.ArgumentParser(description="Ingest NASA POWER daily weather into Parquet.")
    parser.add_argument("--start", type=date.fromisoformat, default=START_DATE, help="YYYY-MM-DD")
    parser.add_argument("--end", type=date.fromisoformat, default=END_DATE, help="YYYY-MM-DD")
    args = parser.parse_args()

    if args.start > args.end:
        parser.error(f"--start ({args.start}) must be on or before --end ({args.end})")

    result = run_pipeline(args.start, args.end)

    if result.status == "success":
        print(f"[OK] Run {result.run_id}: {result.rows_written} rows written")
        return 0
    print(f"[FAILED] Run {result.run_id}: {result.error_message}")
    return 1


if __name__ == "__main__":
    sys.exit(main())