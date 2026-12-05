"""Trigger rules and payout ladders.

Payouts are fractions of principal (0.25 = 25%). Intensity is the maximum wind in
the box (kt) for cyclones and the magnitude for earthquakes; a Ladder works the
same way for both.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src import config

EVENT_COLUMNS = ["event_id", "name", "date", "year", "intensity", "category", "payout", "landfall_in_box"]
QUAKE_EVENT_COLUMNS = [*EVENT_COLUMNS, "mag_type", "depth_km", "lon", "lat", "url"]


def category_from_wind(kt: float) -> int | None:
    """Saffir-Simpson category (0 below Cat 1), or None if the wind is unknown."""
    if kt is None or not np.isfinite(kt):
        return None
    return int(sum(kt >= config.SAFFIR_SIMPSON_KT[c] for c in range(1, 6)))


@dataclass(frozen=True)
class Ladder:
    """(threshold, payout) tiers. An event pays the payout of the highest tier it reaches."""
    tiers: tuple[tuple[float, float], ...]

    def __init__(self, tiers):
        tiers = tuple(sorted((float(t), float(p)) for t, p in tiers))
        if not tiers:
            raise ValueError("ladder needs at least one tier")
        if len({t for t, _ in tiers}) != len(tiers):
            raise ValueError("duplicate thresholds")
        if not all(0 < p <= 1 for _, p in tiers):
            raise ValueError("payouts must be between 0 and 100%")
        object.__setattr__(self, "tiers", tiers)

    @property
    def thresholds(self) -> tuple[float, ...]:
        return tuple(t for t, _ in self.tiers)

    def payout(self, intensity: float) -> float:
        if intensity is None or not np.isfinite(intensity):
            return 0.0
        met = [p for t, p in self.tiers if intensity >= t]  # tiers are sorted by threshold
        return met[-1] if met else 0.0


def simple_ladder(threshold: float) -> Ladder:
    """Pays 100% at or above `threshold`."""
    return Ladder([(threshold, 1.0)])


def category_ladder(cat_payouts: dict[int, float]) -> Ladder:
    """Cyclone ladder from {category: payout}, e.g. {3: 0.25, 4: 0.5, 5: 1.0}."""
    return Ladder([(config.SAFFIR_SIMPSON_KT[c], p) for c, p in cat_payouts.items()])


def _paying(df: pd.DataFrame, intensity: str, ladder: Ladder) -> pd.DataFrame:
    df = df.assign(payout=df[intensity].map(ladder.payout).astype(float))
    return df[df["payout"] > 0]


def apply_trigger(crossings: pd.DataFrame, ladder: Ladder) -> pd.DataFrame:
    """Cyclone crossings (geometry.crossings) → paying events, dated at the in-box wind maximum."""
    if len(crossings) == 0:
        return pd.DataFrame(columns=EVENT_COLUMNS)
    cx = _paying(crossings, "max_wind_in_box", ladder)
    ev = pd.DataFrame({
        "event_id": cx["storm_id"],
        "name": cx["name"],
        "date": cx["max_wind_time"],
        "year": cx["year"].astype(int),
        "intensity": cx["max_wind_in_box"].astype(float),
        "category": cx["max_wind_in_box"].map(category_from_wind),
        "payout": cx["payout"],
        "landfall_in_box": cx["landfall_in_box"].astype(bool),
    })
    return ev.sort_values("date", kind="stable").reset_index(drop=True)


def apply_quake_trigger(hits: pd.DataFrame, ladder: Ladder) -> pd.DataFrame:
    """Earthquakes in the box (geometry.quake_crossings) → paying events.

    Intensity is ComCat's preferred magnitude, whatever its type. The event year is the UTC year.
    """
    if len(hits) == 0:
        return pd.DataFrame(columns=QUAKE_EVENT_COLUMNS)
    h = _paying(hits, "mag", ladder)
    ev = pd.DataFrame({
        "event_id": h["id"],
        "name": h["place"],
        "date": h["time"],
        "year": h["time"].dt.year.astype(int),
        "intensity": h["mag"].astype(float),
        "category": None,
        "payout": h["payout"],
        "landfall_in_box": False,
        "mag_type": h["mag_type"],
        "depth_km": h["depth_km"],
        "lon": h["lon"],
        "lat": h["lat"],
        "url": h["url"],
    })
    return ev.sort_values("date", kind="stable").reset_index(drop=True)
