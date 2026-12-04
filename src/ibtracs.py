"""IBTrACS v04 (global tropical cyclones) → the same track schema as HURDAT2.

Only USA-agency fields are used for intensity, so every basin uses the same
wind convention as HURDAT2: 1-minute sustained wind in knots (USA_WIND, from
JTWC outside the Atlantic and NHC/CPHC in the East/Central Pacific). Other
agencies report 10-minute winds that aren't comparable. Positions are the
IBTrACS combined LAT/LON, which stay continuous across the antimeridian
(e.g. 182°E rather than −178°).
"""
from __future__ import annotations

import io
from os import PathLike
from pathlib import Path

import numpy as np
import pandas as pd

USECOLS = ["SID", "SEASON", "BASIN", "NAME", "ISO_TIME", "NATURE", "LAT", "LON", "TRACK_TYPE",
           "USA_RECORD", "USA_STATUS", "USA_WIND", "USA_PRES"]

# USA_STATUS → HURDAT-style status. Typhoon/super typhoon/tropical cyclone are
# hurricane-strength statuses; the category itself always comes from the wind.
STATUS_MAP = {"TY": "HU", "ST": "HU", "TC": "HU", "HU": "HU", "TS": "TS", "TD": "TD", "MD": "TD",
              "SS": "SS", "SD": "SD", "EX": "EX", "LO": "LO", "WV": "WV", "DB": "DB", "XX": "LO",
              "PT": "EX", "ET": "EX"}
# Used only when there's no USA status. MX (agencies disagree) and NR (not reported)
# are treated as non-tropical so they never count under the tropical-only filter.
NATURE_MAP = {"TS": "TS", "SS": "SS", "ET": "EX", "DS": "DB", "NR": "LO", "MX": "LO"}

COLUMNS = ["storm_id", "name", "year", "datetime", "record_id", "status", "lat", "lon",
           "wind_kt", "pressure_mb", "basin"]


def parse_ibtracs(source: str | PathLike, exclude_basins=("NA",)) -> pd.DataFrame:
    """Parse an IBTrACS `list` CSV (text or path). Drops spur tracks and the
    excluded basins (the Atlantic by default, which HURDAT2 covers)."""
    if isinstance(source, PathLike) or (isinstance(source, str) and "\n" not in source):
        buf = Path(source)
    else:
        buf = io.StringIO(source)
    raw = pd.read_csv(
        buf, skiprows=[1], usecols=USECOLS, keep_default_na=False, na_values=[" ", ""],
        dtype={"SID": str, "BASIN": str, "NAME": str, "NATURE": str, "TRACK_TYPE": str,
               "USA_RECORD": str, "USA_STATUS": str}, low_memory=False,
    )
    raw = raw[~raw["TRACK_TYPE"].fillna("").str.contains("spur")]
    raw = raw[~raw["BASIN"].isin(exclude_basins)]

    status = raw["USA_STATUS"].map(STATUS_MAP)
    status = status.fillna(raw["NATURE"].map(NATURE_MAP)).fillna("LO")
    df = pd.DataFrame({
        "storm_id": raw["SID"],
        "name": raw["NAME"].fillna("NOT_NAMED"),
        "year": raw["SEASON"].astype("int64"),
        "datetime": pd.to_datetime(raw["ISO_TIME"], utc=True),
        "record_id": raw["USA_RECORD"].fillna("").where(lambda s: s == "L", ""),
        "status": status,
        "lat": raw["LAT"].astype(float),
        "lon": raw["LON"].astype(float),
        "wind_kt": pd.to_numeric(raw["USA_WIND"], errors="coerce").astype(float),
        "pressure_mb": pd.to_numeric(raw["USA_PRES"], errors="coerce").astype(float),
        "basin": raw["BASIN"],
    })
    df.loc[df["wind_kt"] < 0, "wind_kt"] = np.nan
    for c in ("storm_id", "name", "record_id", "status", "basin"):
        df[c] = df[c].astype("string")
    df = df.drop_duplicates(["storm_id", "datetime"])
    return df.sort_values(["storm_id", "datetime"], kind="stable").reset_index(drop=True)[COLUMNS]
