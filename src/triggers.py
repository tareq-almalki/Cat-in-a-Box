"""Trigger rules and payout ladders.

Payouts are fractions of principal in [0, 1] (0.25 = 25%). The UI formats them
as percentages. Intensity is max wind in box (kt) for hurricanes and
magnitude for earthquakes; a Ladder doesn't care which.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from src import config

EVENT_COLUMNS = [
    "event_id", "name", "date", "year", "intensity", "category", "payout",
    "landfall_in_box",
]


def category_from_wind(kt: float) -> int | None:
    """Saffir-Simpson category 1–5 from 1-min wind in knots; 0 below Cat 1;
    None if wind is missing."""
    if kt is None or (isinstance(kt, float) and math.isnan(kt)):
        return None
    cat = 0
    for c in (1, 2, 3, 4, 5):
        if kt >= config.SAFFIR_SIMPSON_KT[c]:
            cat = c
    return cat


@dataclass(frozen=True)
class Ladder:
    """Tiers of (threshold, payout). Payout = payout of the highest tier whose
    threshold the intensity meets (>=); 0 if none."""
    tiers: tuple[tuple[float, float], ...]

    def __init__(self, tiers):
        tiers = tuple(sorted((float(t), float(p)) for t, p in tiers))
        if not tiers:
            raise ValueError("ladder needs at least one tier")
        ths = [t for t, _ in tiers]
        if len(set(ths)) != len(ths):
            raise ValueError("duplicate thresholds")
        for _, p in tiers:
            if not 0 < p <= 1:
                raise ValueError(f"payout {p} must be in (0, 1]")
        object.__setattr__(self, "tiers", tiers)

    @property
    def thresholds(self) -> tuple[float, ...]:
        return tuple(t for t, _ in self.tiers)

    @property
    def min_threshold(self) -> float:
        return self.tiers[0][0]

    def payout(self, intensity: float) -> float:
        if intensity is None or not np.isfinite(intensity):
            return 0.0
        out = 0.0
        for t, p in self.tiers:
            if intensity >= t:
                out = p
        return out


def simple_ladder(threshold: float) -> Ladder:
    """100% payout at or above `threshold`."""
    return Ladder([(threshold, 1.0)])


def category_ladder(cat_payouts: dict[int, float]) -> Ladder:
    """Hurricane ladder from {category: payout}, e.g. {3: .25, 4: .5, 5: 1}."""
    return Ladder([(config.SAFFIR_SIMPSON_KT[c], p) for c, p in cat_payouts.items()])


def apply_trigger(crossings: pd.DataFrame, ladder: Ladder) -> pd.DataFrame:
    """Hurricane crossings (from geometry.crossings) → triggering events.

    Intensity = max wind in box; event date = time of that maximum.
    """
    if len(crossings) == 0:
        return pd.DataFrame(columns=EVENT_COLUMNS)
    cx = crossings.copy()
    cx["payout"] = cx["max_wind_in_box"].map(ladder.payout)
    cx = cx[cx["payout"] > 0]
    ev = pd.DataFrame({
        "event_id": cx["storm_id"],
        "name": cx["name"],
        "date": cx["max_wind_time"],
        "year": cx["year"].astype(int),
        "intensity": cx["max_wind_in_box"].astype(float),
        "category": cx["max_wind_in_box"].map(category_from_wind),
        "payout": cx["payout"].astype(float),
        "landfall_in_box": cx["landfall_in_box"].astype(bool),
    })
    return ev.sort_values("date", kind="stable").reset_index(drop=True)


QUAKE_EVENT_COLUMNS = [*EVENT_COLUMNS, "mag_type", "depth_km", "lon", "lat", "url"]


def apply_quake_trigger(hits: pd.DataFrame, ladder: Ladder) -> pd.DataFrame:
    """Earthquakes already inside the box (geometry.quake_crossings) →
    triggering events. Intensity = magnitude as reported by ComCat (its
    preferred magnitude, whatever its type). Event year = UTC year."""
    if len(hits) == 0:
        return pd.DataFrame(columns=QUAKE_EVENT_COLUMNS)
    h = hits.copy()
    h["payout"] = h["mag"].map(ladder.payout)
    h = h[h["payout"] > 0]
    ev = pd.DataFrame({
        "event_id": h["id"],
        "name": h["place"],
        "date": h["time"],
        "year": h["time"].dt.year.astype(int),
        "intensity": h["mag"].astype(float),
        "category": None,
        "payout": h["payout"].astype(float),
        "landfall_in_box": False,
        "mag_type": h["mag_type"],
        "depth_km": h["depth_km"],
        "lon": h["lon"],
        "lat": h["lat"],
        "url": h["url"],
    })
    return ev.sort_values("date", kind="stable").reset_index(drop=True)
