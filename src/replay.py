"""Storm replay: one cyclone's track over time against a box, for the Explorer's replay dialog.

The track is sampled every STEP_MINUTES with the same linear interpolation as geometry.py, so moments here are
accurate to about that step. The payout itself always comes from geometry.crossings (exact clipping); this
module only tells the story of how the storm got there.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import shapely
from shapely.geometry.base import BaseGeometry

from src import config
from src.geometry import wrapped
from src.triggers import category_from_wind

STEP_MINUTES = 10


@dataclass(frozen=True)
class Moment:
    label: str
    time: pd.Timestamp
    wind_kt: float
    lon: float
    lat: float


def sample(fixes: pd.DataFrame, poly: BaseGeometry, tropical_only: bool = True,
           step_minutes: int = STEP_MINUTES) -> pd.DataFrame:
    """Track sampled every `step_minutes` (plus every fix): time, lon, lat, wind_kt, status, in_box, eligible.

    `eligible` is the tropical-phase filter: a sample takes the status of the nearer fix in time."""
    f = fixes.sort_values("datetime", kind="stable").reset_index(drop=True)
    t_fix = f["datetime"].to_numpy("datetime64[ns]").astype("int64").astype(float)
    step = step_minutes * 60e9
    t = np.union1d(np.arange(t_fix[0], t_fix[-1] + 1, step), t_fix)
    lon = np.interp(t, t_fix, f["lon"].to_numpy(float))
    lat = np.interp(t, t_fix, f["lat"].to_numpy(float))
    wind = np.interp(t, t_fix, f["wind_kt"].to_numpy(float))  # NaN where an end is unknown, as in geometry.py
    nearer = np.clip(np.searchsorted(t_fix, t), 1, len(t_fix) - 1) if len(t_fix) > 1 else np.zeros(len(t), int)
    if len(t_fix) > 1:
        # [0, 0.5) of a leg takes the earlier fix's status, [0.5, 1] the later one's, as in geometry.py
        nearer = np.where(np.abs(t - t_fix[nearer - 1]) < np.abs(t_fix[nearer] - t), nearer - 1, nearer)
    status = f["status"].astype(str).to_numpy()[nearer]
    area = wrapped(poly)
    shapely.prepare(area)
    return pd.DataFrame({
        "time": pd.to_datetime(np.round(t).astype("int64"), unit="ns", utc=True),
        "lon": lon, "lat": lat, "wind_kt": wind, "status": status,
        "in_box": shapely.covers(area, shapely.points(lon, lat)),
        "eligible": np.isin(status, list(config.TROPICAL_STATUSES)) if tropical_only else np.ones(len(t), bool),
    })


def moments(samples: pd.DataFrame, threshold_kt: float) -> list[Moment]:
    """Key moments in time order: first record, entered the box, reached the trigger, strongest in the box,
    left the box, lifetime peak. Missing moments are left out (e.g. no trigger)."""
    s = samples
    box = s[s.in_box & s.eligible]
    out: list[tuple[str, pd.Series]] = [("First record", s.iloc[0])]
    if len(box):
        out.append(("Entered the box", box.iloc[0]))
        hit = box[box.wind_kt >= threshold_kt]
        if len(hit):
            out.append((f"Reached the trigger ({threshold_kt:.0f} kt) in the box", hit.iloc[0]))
        if box.wind_kt.notna().any():
            out.append(("Strongest wind in the box", box.loc[box.wind_kt.idxmax()]))
        out.append(("Left the box", box.iloc[-1]))
    if s.wind_kt.notna().any():
        out.append(("Lifetime peak", s.loc[s.wind_kt.idxmax()]))
    out.sort(key=lambda x: x[1].time)
    return [Moment(label, r.time, float(r.wind_kt), float(r.lon), float(r.lat)) for label, r in out]


def describe(wind_kt: float) -> str:
    if not np.isfinite(wind_kt):
        return "wind unknown"
    c = category_from_wind(wind_kt)
    name = f"Category {c}" if c else "tropical storm" if wind_kt >= 34 else "tropical depression"
    return f"{wind_kt:.0f} kt ({wind_kt * config.KT_TO_MPH:.0f} mph), {name}"
