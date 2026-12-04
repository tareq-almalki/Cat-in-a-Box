"""Saved boxes and the live check: "would this event have triggered your bond?"

Saved boxes are plain, serialisable records (polygon as WKT, (lon, lat)) so
they can live in Streamlit session state and, later, in share links.
"""
from __future__ import annotations

from dataclasses import dataclass, field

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
    peril: str                                   # "hurricane" | "earthquake"
    wkt: str                                     # polygon, (lon, lat)
    tiers: tuple[tuple[float, float], ...]       # (threshold, payout 0–1); kt or magnitude
    max_depth_km: float | None = None            # earthquakes only
    note: str = field(default="", compare=False)

    @property
    def polygon(self):
        return shapely.from_wkt(self.wkt)

    @property
    def ladder(self) -> Ladder:
        return Ladder(self.tiers)

    def describe(self) -> str:
        unit = "kt" if self.peril == "hurricane" else "M"
        tiers = ", ".join(
            (f"M{t:g}" if unit == "M" else f"{t:g} kt") + f" → {p:.0%}" for t, p in self.tiers
        )
        depth = f", depth ≤ {self.max_depth_km:g} km" if self.max_depth_km is not None else ""
        return tiers + depth


def default_saved_boxes() -> list[SavedBox]:
    """Earthquake presets with the default trigger, so the Live tab has
    something to check against before the user saves their own."""
    return [
        SavedBox(p.name, "earthquake", p.polygon.wkt,
                 tiers=((config.QUAKE_DEFAULT_MIN_MAG, 1.0),),
                 max_depth_km=config.QUAKE_DEFAULT_MAX_DEPTH_KM, note="example")
        for p in presets_for("earthquake")
    ]


def check_live(feed: pd.DataFrame, boxes: list[SavedBox]) -> pd.DataFrame:
    """One row per feed event, with:
      status  — triggers / in box, below trigger / outside saved boxes
      boxes   — names of the boxes involved (those it triggers if any, else
                those it's inside), comma-separated
      payout  — the largest payout among triggered boxes (0 if none)
    "Inside" means epicenter in the polygon; the depth limit is part of the
    trigger, so a too-deep event inside the box is "below trigger".
    Hurricane boxes are ignored.
    """
    out = feed.copy()
    out["status"] = STATUS_OUTSIDE
    out["boxes"] = ""
    out["payout"] = 0.0
    if len(out) == 0:
        return out
    trig: dict[str, list[str]] = {}
    inside: dict[str, list[str]] = {}
    for b in boxes:
        if b.peril != "earthquake":
            continue
        hits = quake_crossings(feed, b.polygon, max_depth_km=None)
        lad = b.ladder
        for r in hits.itertuples():
            depth_ok = b.max_depth_km is None or (pd.notna(r.depth_km) and r.depth_km <= b.max_depth_km)
            pay = lad.payout(r.mag) if depth_ok else 0.0
            if pay > 0:
                trig.setdefault(r.id, []).append(b.name)
                idx = out.index[out.id == r.id]
                out.loc[idx, "payout"] = out.loc[idx, "payout"].clip(lower=pay)
            else:
                inside.setdefault(r.id, []).append(b.name)
    for i, names in inside.items():
        m = out.id == i
        out.loc[m, "status"] = STATUS_BELOW
        out.loc[m, "boxes"] = ", ".join(names)
    for i, names in trig.items():
        m = out.id == i
        out.loc[m, "status"] = STATUS_TRIGGERS
        out.loc[m, "boxes"] = ", ".join(names)
    return out
