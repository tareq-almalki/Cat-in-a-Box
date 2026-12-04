"""Print one storm's track from the built parquet (works from any folder).

    python scripts/show_storm.py AL092022          # Ian 2022
    python scripts/show_storm.py AL041992 AL122005 # Andrew, Katrina
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config  # noqa: E402

COLS = ["datetime", "status", "lat", "lon", "wind_kt", "pressure_mb", "record_id"]

df = pd.read_parquet(config.HURDAT_ATL_PARQUET)
for sid in sys.argv[1:] or ["AL092022"]:
    s = df[df.storm_id == sid.upper()]
    if s.empty:
        print(f"{sid}: not found")
        continue
    print(f"\n{sid.upper()} {s['name'].iloc[0]}  ({len(s)} fixes, peak {s.wind_kt.max():.0f} kt)")
    print(s[COLS].to_string(index=False))
