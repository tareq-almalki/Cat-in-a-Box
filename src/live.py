"""Saved boxes, and the live check: would this earthquake have triggered one of them?

A saved box is a plain record (polygon as WKT in (lon, lat)), so it fits in Streamlit session state.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
import shapely

from src import config
from src.geometry import quake_crossings
from src.presets import presets_for
from src.triggers import Ladder

STATUS_TRIGGERS = "triggers"
STATUS_BELOW = "in box, below trigger"
STATUS_OUTSIDE = "outside saved boxes"
STATUS_ORDER = {STATUS_TRIGGERS: 0, STATUS_BELOW: 1, STATUS_OUTSIDE: 2}


@dataclass(frozen=True)
class SavedBox:
    name: str
    peril: str                              # "hurricane" or "earthquake"
    wkt: str                                # polygon in (lon, lat)
    tiers: tuple[tuple[float, float], ...]  # (threshold, payout 0–1); kt or magnitude
    max_depth_km: float | None = None       # earthquakes only

    @property
    def polygon(self):
        return shapely.from_wkt(self.wkt)

    def describe(self) -> str:
        fmt = (lambda t: f"M{t:g}") if self.peril == "earthquake" else (lambda t: f"{t:g} kt")
        text = ", ".join(f"{fmt(t)} → {p:.0%}" for t, p in self.tiers)
        return text + (f", depth ≤ {self.max_depth_km:g} km" if self.max_depth_km is not None else "")


def default_saved_boxes() -> list[SavedBox]:
    """The earthquake presets with the default trigger, so the Live tab has boxes from the start."""
    return [SavedBox(p.name, "earthquake", p.polygon.wkt, ((config.QUAKE_DEFAULT_MIN_MAG, 1.0),),
                     config.QUAKE_DEFAULT_MAX_DEPTH_KM)
            for p in presets_for("earthquake")]


def check_live(feed: pd.DataFrame, boxes: list[SavedBox]) -> pd.DataFrame:
    """The feed with three added columns:

    status  triggers / in box, below trigger / outside saved boxes
    boxes   the boxes it triggers, or else the boxes it falls in (comma-separated)
    payout  the largest payout among the boxes it triggers

    "In a box" means the epicenter is inside. The depth limit is part of the trigger,
    so an event inside a box but too deep is "below trigger". Hurricane boxes are skipped.
    """
    triggered: dict[str, list[str]] = {}
    inside: dict[str, list[str]] = {}
    payout: dict[str, float] = {}
    for b in boxes:
        if b.peril != "earthquake":
            continue
        ladder = Ladder(b.tiers)
        for r in quake_crossings(feed, b.polygon).itertuples():
            deep = b.max_depth_km is not None and not r.depth_km <= b.max_depth_km
            pay = 0.0 if deep else ladder.payout(r.mag)
            if pay > 0:
                triggered.setdefault(r.id, []).append(b.name)
                payout[r.id] = max(payout.get(r.id, 0.0), pay)
            else:
                inside.setdefault(r.id, []).append(b.name)

    ids = feed["id"]
    return feed.assign(
        status=np.select([ids.isin(triggered), ids.isin(inside)], [STATUS_TRIGGERS, STATUS_BELOW], STATUS_OUTSIDE),
        boxes=[", ".join(triggered.get(i) or inside.get(i) or []) for i in ids],
        payout=ids.map(payout).fillna(0.0).astype(float),
    )
