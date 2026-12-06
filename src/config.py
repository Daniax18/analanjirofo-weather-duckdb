"""Central configuration for the Analanjirofo - Antsinanana weather pipeline."""
from datetime import date
from pathlib import Path

# --- Paths ---
# Project root = parent of the src/ folder, so paths work wherever you run from
PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "pipeline.duckdb"
LOG_DIR = PROJECT_ROOT / "logs"
LOG_FILE = LOG_DIR / "pipeline.log"

for directory in (RAW_DIR, LOG_DIR):
    directory.mkdir(parents=True, exist_ok=True)

# --- Location: Mahanoro, Analanjirofo - Antsinanana region, Madagascar ---
LOCATION_NAME = "Mahanoro"
LATITUDE = -19.90
LONGITUDE = 48.80

# --- Period: 2 full years ---
START_DATE = date(2024, 1, 1)
END_DATE = date(2025, 12, 31)

# --- NASA POWER API ---
API_BASE_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
API_COMMUNITY = "AG"  # Agroclimatology community
API_PARAMETERS = {
    # NASA parameter -> our column name
    "T2M": "temp_mean_c",
    "T2M_MAX": "temp_max_c",
    "T2M_MIN": "temp_min_c",
    "PRECTOTCORR": "precipitation_mm",
    "RH2M": "relative_humidity_pct",   # Relative humidity at 2 m (%)
    "GWETROOT": "soil_wetness_root_frac",  # Root zone soil wetness (0 = dry, 1 = saturated)
}
API_FILL_VALUE = -999  # NASA POWER marker for missing data

# --- Retry policy ---
API_TIMEOUT_SECONDS = 30
API_MAX_ATTEMPTS = 3
API_BACKOFF_SECONDS = 2  # wait 2s, then 4s between attempts