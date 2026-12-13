"""Paths, data sources and thresholds. Coordinates in src/ are (lon, lat), with west and south negative."""
from pathlib import Path

# --- Paths --------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
RAW_README = RAW_DIR / "README.md"

HURDAT_ATL_PARQUET = PROCESSED_DIR / "hurdat_atl.parquet"
HURDAT_ATL_STORMS_PARQUET = PROCESSED_DIR / "hurdat_atl_storms.parquet"
IBTRACS_PARQUET = PROCESSED_DIR / "ibtracs_global.parquet"
IBTRACS_STORMS_PARQUET = PROCESSED_DIR / "ibtracs_global_storms.parquet"
QUAKES_PARQUET = PROCESSED_DIR / "quakes_m5.parquet"
IBTRACS_RAW_DIR = RAW_DIR / "ibtracs"
QUAKES_RAW_DIR = RAW_DIR / "comcat"

# --- HURDAT2 (Atlantic hurricanes) ----------------------------------------------
# Pinned revision; `build_data.py --latest` uses the newest file on the NHC data page instead.
NHC_DATA_PAGE = "https://www.nhc.noaa.gov/data/"
NHC_HURDAT_BASE = "https://www.nhc.noaa.gov/data/hurdat/"
HURDAT_ATL_FILE = "hurdat2-1851-2025-092326.txt"
HURDAT_MISSING = -999          # documented missing-value marker
HURDAT_MISSING_WIND_OLD = -99  # unknown wind in some early records
TROPICAL_STATUSES = frozenset({"HU", "TS", "TD", "SS", "SD"})

# --- IBTrACS (tropical cyclones outside the Atlantic) ----------------------------
IBTRACS_BASE = ("https://www.ncei.noaa.gov/data/"
                "international-best-track-archive-for-climate-stewardship-ibtracs/v04r01/access/csv/")
IBTRACS_FILE = "ibtracs.{basin}.list.v04r01.csv"
IBTRACS_BASINS = ("EP", "WP", "NI", "SI", "SP", "SA")  # NA is left out: HURDAT2 covers it
IBTRACS_FIRST_YEAR = 1945  # USA_WIND, the only wind used, is sparse before then

# --- USGS ComCat (earthquakes) --------------------------------------------------
USGS_QUERY_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
USGS_COUNT_URL = "https://earthquake.usgs.gov/fdsnws/event/1/count"
USGS_FEED_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/{level}_{period}.geojson"
USGS_MAX_EVENTS_PER_QUERY = 20_000  # the API stops here without saying so
QUAKE_MIN_MAG = 5.0
QUAKE_CATALOG_START = "1900-01-01"

# --- Saffir-Simpson lower bounds, 1-minute sustained wind in knots ----------------
SAFFIR_SIMPSON_KT = {1: 64, 2: 83, 3: 96, 4: 113, 5: 137}
KT_TO_MPH = 1.15078

# --- Default windows and triggers --------------------------------------------------
DEFAULT_START_YEAR = 1900
IBTRACS_DEFAULT_START_YEAR = 1980
QUAKE_DEFAULT_START_YEAR = 1900
QUAKE_DEFAULT_MIN_MAG = 7.0
QUAKE_DEFAULT_MAX_DEPTH_KM = 100

# Start years in the sensitivity table. 1966: routine satellite coverage. 1964: WWSSN
# seismograph network. 1973: the NEIC PDE catalog begins.
SENSITIVITY_START_YEARS = (1851, 1900, 1950, 1966, 1980)
IBTRACS_SENSITIVITY_START_YEARS = (1950, 1966, 1980, 2000)
QUAKE_SENSITIVITY_START_YEARS = (1900, 1950, 1964, 1973, 2000)

# --- Near misses (basis risk), METHODOLOGY.md §6.1 ------------------------------------
NEAR_MISS_KM = 50     # how far outside the box an event still counts as a near miss
NEAR_MISS_KT = 10     # cyclones: in the box, at most this far below the lowest threshold
NEAR_MISS_MAG = 0.3   # earthquakes: the same, in magnitude units

# --- Limits on boxes and inputs from users and share links ---------------------------
# A 400 deg² box takes up to ~10 s the first time in the busiest basin (West Pacific).
# Bigger boxes would let a single link tie up a public server. Presets are much smaller.
MAX_BOX_AREA_DEG2 = 400  # about 20° × 20°
MAX_BOX_VERTICES = 100
MAX_LADDER_TIERS = 10
MAX_SAVED_BOXES = 30
