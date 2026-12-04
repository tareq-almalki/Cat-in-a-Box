"""HURDAT2 parsing.

Pure functions: text in, DataFrame out. No network access here; downloading
lives in scripts/build_data.py.

Format reference: https://www.nhc.noaa.gov/data/hurdat/hurdat2-format-atl-1851-2021.pdf
  header: BBNNYYYY, NAME, N_LINES,
  data:   YYYYMMDD, HHMM, record_id, status, lat, lon, wind_kt, pressure_mb,
          r34_ne, r34_se, r34_sw, r34_nw, r50_*, r64_* (12 radii) [, rmw_nm]
The radius-of-max-wind column was added in the 2022 format revision; older
files (and the snippet in the tests) have 20 fields per data line.
"""
from __future__ import annotations

from os import PathLike
from pathlib import Path

import numpy as np
import pandas as pd

from src import config

QUADS = ("ne", "se", "sw", "nw")
RADII_COLS = [f"r{k}_{q}" for k in (34, 50, 64) for q in QUADS]
COLUMNS = [
    "storm_id", "name", "year", "datetime", "record_id", "status",
    "lat", "lon", "wind_kt", "pressure_mb", *RADII_COLS, "rmw_nm",
]


class HurdatFormatError(ValueError):
    """Raised when the file violates the HURDAT2 structure."""


def parse_lat(s: str) -> float:
    s = s.strip()
    v, h = float(s[:-1]), s[-1]
    if h == "N":
        return v
    if h == "S":
        return -v
    raise ValueError(f"bad latitude {s!r}")


def parse_lon(s: str) -> float:
    s = s.strip()
    v, h = float(s[:-1]), s[-1]
    if h == "E":
        return v
    if h == "W":
        return -v
    raise ValueError(f"bad longitude {s!r}")


def _num(s: str) -> float:
    """Integer field → float, with HURDAT sentinels (-999, and -99 for some
    early-era winds) mapped to NaN."""
    v = int(s)
    if v in (config.HURDAT_MISSING, config.HURDAT_MISSING_WIND_OLD):
        return np.nan
    return float(v)


def _is_header(fields: list[str]) -> bool:
    return len(fields) == 3 and fields[0][:2].isalpha() and len(fields[0]) == 8


def parse_hurdat2(source: str | PathLike) -> pd.DataFrame:
    """Parse HURDAT2 text (or a path to it) into one row per fix.

    Validates that each storm has exactly the number of data lines its header
    declares. Returns columns in COLUMNS order, sorted by storm then time.
    """
    if isinstance(source, PathLike) or (isinstance(source, str) and "\n" not in source):
        text = Path(source).read_text(encoding="utf-8")
    else:
        text = source

    rows: list[tuple] = []
    storm_id = name = None
    year = expected = seen = 0

    def close_storm():
        if storm_id is not None and seen != expected:
            raise HurdatFormatError(
                f"{storm_id}: header declares {expected} lines, found {seen}"
            )

    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        fields = [f.strip() for f in line.rstrip().rstrip(",").split(",")]
        if _is_header(fields):
            close_storm()
            storm_id, name = fields[0], fields[1]
            year = int(storm_id[4:8])
            expected, seen = int(fields[2]), 0
            continue
        if storm_id is None:
            raise HurdatFormatError(f"line {lineno}: data before any header")
        if len(fields) not in (20, 21):
            raise HurdatFormatError(f"line {lineno}: expected 20/21 fields, got {len(fields)}")

        date, hhmm, rid, status = fields[0], fields[1].zfill(4), fields[2], fields[3]
        dt = pd.Timestamp(
            year=int(date[:4]), month=int(date[4:6]), day=int(date[6:8]),
            hour=int(hhmm[:2]), minute=int(hhmm[2:]), tz="UTC",
        )
        radii = [_num(f) for f in fields[8:20]]
        rmw = _num(fields[20]) if len(fields) == 21 else np.nan
        rows.append((
            storm_id, name, year, dt, rid, status,
            parse_lat(fields[4]), parse_lon(fields[5]),
            _num(fields[6]), _num(fields[7]), *radii, rmw,
        ))
        seen += 1
    close_storm()

    df = pd.DataFrame(rows, columns=COLUMNS)
    df["year"] = df["year"].astype("int64")
    df["datetime"] = pd.to_datetime(df["datetime"], utc=True)
    for c in ("storm_id", "name", "record_id", "status"):
        df[c] = df[c].astype("string")
    # stable sort keeps file order within a storm if any timestamps tie
    return df.sort_values(["storm_id", "datetime"], kind="stable").reset_index(drop=True)


def storm_summary(df: pd.DataFrame) -> pd.DataFrame:
    """One row per storm: bounding box (lon/lat) for fast prefiltering, plus
    lifetime stats for display. The bbox is used to skip storms before any
    Shapely work; lifetime max wind is NOT used for triggering."""
    g = df.groupby("storm_id", sort=True)
    out = g.agg(
        name=("name", "first"),
        year=("year", "first"),
        start=("datetime", "min"),
        end=("datetime", "max"),
        n_fixes=("datetime", "size"),
        min_lon=("lon", "min"),
        max_lon=("lon", "max"),
        min_lat=("lat", "min"),
        max_lat=("lat", "max"),
        max_wind_kt=("wind_kt", "max"),
        min_pressure_mb=("pressure_mb", "min"),
    )
    out["has_landfall"] = g["record_id"].apply(lambda s: bool((s == "L").any()))
    return out.reset_index()
