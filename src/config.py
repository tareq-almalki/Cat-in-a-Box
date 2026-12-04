"""Constants: paths, source URLs, thresholds.

Coordinate convention inside src/: (lon, lat). Longitudes are signed
(west/south negative).
"""
from pathlib import Path

# --- Paths -------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"

HURDAT_ATL_PARQUET = PROCESSED_DIR / "hurdat_atl.parquet"
HURDAT_ATL_STORMS_PARQUET = PROCESSED_DIR / "hurdat_atl_storms.parquet"
QUAKES_PARQUET = PROCESSED_DIR / "quakes_m5.parquet"
IBTRACS_PARQUET = PROCESSED_DIR / "ibtracs_global.parquet"
IBTRACS_STORMS_PARQUET = PROCESSED_DIR / "ibtracs_global_storms.parquet"
IBTRACS_RAW_DIR = RAW_DIR / "ibtracs"
QUAKES_RAW_DIR = RAW_DIR / "comcat"
RAW_README = RAW_DIR / "README.md"

# --- HURDAT2 sources -----------------------------------------------------------
# Pinned revision for reproducibility. `scripts/build_data.py --latest` discovers
# the newest file linked from the NHC data page instead.
NHC_DATA_PAGE = "https://www.nhc.noaa.gov/data/"
NHC_HURDAT_BASE = "https://www.nhc.noaa.gov/data/hurdat/"
HURDAT_ATL_FILE = "hurdat2-1851-2025-092326.txt"
HURDAT_NEPAC_FILE = "hurdat2-nepac-1949-2025-092926.txt"  # not used until later

# --- IBTrACS (global tropical cyclones) ------------------------------------------
# v04r01 per-basin CSVs. NA (North Atlantic) is excluded: HURDAT2 covers it.
IBTRACS_BASE = ("https://www.ncei.noaa.gov/data/"
                "international-best-track-archive-for-climate-stewardship-ibtracs/v04r01/access/csv/")
IBTRACS_FILE = "ibtracs.{basin}.list.v04r01.csv"
IBTRACS_BASINS = ("EP", "WP", "NI", "SI", "SP", "SA")
# USA_WIND (1-min, kt) is the only wind used. It's sparse before the satellite era.
IBTRACS_FIRST_YEAR = 1945
IBTRACS_DEFAULT_START_YEAR = 1980
IBTRACS_SENSITIVITY_START_YEARS = (1950, 1966, 1980, 2000)

# --- HURDAT2 format ------------------------------------------------------------
HURDAT_MISSING = -999          # documented missing-value sentinel
HURDAT_MISSING_WIND_OLD = -99  # some early records use -99 for unknown wind
TROPICAL_STATUSES = frozenset({"HU", "TS", "TD", "SS", "SD"})
NON_TROPICAL_STATUSES = frozenset({"EX", "LO", "WV", "DB"})

# --- Saffir-Simpson (1-min sustained wind, knots), lower bounds -----------------
# Category -> minimum kt. "TS" is tropical-storm strength.
SAFFIR_SIMPSON_KT = {
    "TS": 34,
    1: 64,
    2: 83,
    3: 96,
    4: 113,
    5: 137,
}
KT_TO_MPH = 1.15078

# --- Limits on user-supplied boxes (drawn or from a share link) --------------------
# A box this size can still take ~10 s the first time in the busiest basin (West Pacific);
# larger boxes would let one link tie up a public server. Presets are far smaller.
MAX_BOX_AREA_DEG2 = 400        # e.g. 20° × 20°
MAX_BOX_VERTICES = 100
MAX_LADDER_TIERS = 10
MAX_SAVED_BOXES = 30

# --- USGS ComCat (Phase 4) -----------------------------------------------------
USGS_QUERY_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
USGS_FEED_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/{level}_{period}.geojson"
USGS_MAX_EVENTS_PER_QUERY = 20_000
# Global historical catalog: every M>=5 earthquake from this date to the build date.
QUAKE_MIN_MAG = 5.0
QUAKE_CATALOG_START = "1900-01-01"

# --- Statistics ------------------------------------------------------------------
# Start years for the sensitivity table; 1966 ≈ start of routine satellite coverage.
SENSITIVITY_START_YEARS = (1851, 1900, 1950, 1966, 1980)
DEFAULT_START_YEAR = 1900
# Earthquake windows: 1964 ≈ WWSSN-era global coverage; 1973 = start of the NEIC PDE catalog.
QUAKE_SENSITIVITY_START_YEARS = (1900, 1950, 1964, 1973, 2000)
QUAKE_DEFAULT_START_YEAR = 1900
QUAKE_DEFAULT_MIN_MAG = 7.0
QUAKE_DEFAULT_MAX_DEPTH_KM = 100
