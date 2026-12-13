"""Near misses: events that came close to triggering but didn't. They show basis risk (METHODOLOGY.md §6.1).

Three kinds, checked in this order, one per event:

outside the box  reached the trigger threshold within NEAR_MISS_KM of the box, but not inside it
                 (cyclones: strongest wind of the eligible track in the widened box, with the distance being
                 the eligible track's closest approach to the box; quakes: the epicentre)
too deep         earthquakes only: in the box and strong enough, but deeper than the depth limit
just below       in the box, but up to NEAR_MISS_KT (cyclones) or NEAR_MISS_MAG (quakes) short of the threshold

Distances use a local flat projection centred on the box (x = lon·cos φ₀, y = lat, both × 111.195 km),
which is accurate to a few percent for regional boxes.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from shapely.affinity import affine_transform
from shapely.geometry import MultiLineString, Point
from shapely.ops import nearest_points
from shapely.geometry.base import BaseGeometry

from src import config
from src.geometry import wrap_copies
from src.triggers import category_from_wind

KM_PER_DEG = 111.195
OUTSIDE, TOO_DEEP, JUST_BELOW = "outside the box", "too deep", "just below"
COLUMNS = ["event_id", "name", "date", "year", "kind", "intensity", "lon", "lat", "distance_km", "detail"]


def _to_km(poly: BaseGeometry) -> tuple:
    """Affine parameters (for shapely.affinity.affine_transform) from degrees to local km, and back."""
    phi0 = math.radians(poly.centroid.y)
    kx = KM_PER_DEG * math.cos(phi0)
    return (kx, 0, 0, KM_PER_DEG, 0, 0), (1 / kx, 0, 0, 1 / KM_PER_DEG, 0, 0)


def widen(poly: BaseGeometry, km: float) -> BaseGeometry:
    """The box grown by `km` on every side."""
    fwd, back = _to_km(poly)
    return affine_transform(affine_transform(poly, fwd).buffer(km), back)


def _great_circle_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Haversine distance on a sphere of radius 6371 km."""
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


def distance_km(poly: BaseGeometry, lon: float, lat: float) -> float:
    """Great-circle distance from a point to the box's nearest point (0 inside), trying the ±360° copies.

    The nearest point is found in the box's local flat projection, which is exact enough for regional boxes;
    the distance itself is great-circle, so it stays right for events thousands of km away (the Live tab)."""
    fwd, back = _to_km(poly)
    pt = Point(lon, lat)
    best = math.inf
    for c in wrap_copies(poly):
        if c.covers(pt):
            return 0.0
        near = affine_transform(nearest_points(affine_transform(c, fwd), affine_transform(pt, fwd))[0], back)
        best = min(best, _great_circle_km(lon, lat, near.x, near.y))
    return best


def eligible_track(fixes: pd.DataFrame, tropical_only: bool = True) -> BaseGeometry | None:
    """The part of a track the trigger can use, as geometry.py sees it: with the tropical-phase filter on, each
    leg's first half takes the start fix's status and its second half the end fix's. None if no part is eligible."""
    f = fixes.sort_values("datetime", kind="stable")
    pts = f[["lon", "lat"]].to_numpy(float)
    ok = (f["status"].astype(str).isin(config.TROPICAL_STATUSES).to_numpy() if tropical_only
          else np.ones(len(f), bool))
    if len(pts) == 1:
        return Point(pts[0]) if ok[0] else None
    pieces = []
    for i in range(len(pts) - 1):
        mid = (pts[i] + pts[i + 1]) / 2
        if ok[i]:
            pieces.append([pts[i], mid])
        if ok[i + 1]:
            pieces.append([mid, pts[i + 1]])
    return MultiLineString(pieces) if pieces else None


def closest_approach(poly: BaseGeometry, line: BaseGeometry) -> tuple[float, float, float]:
    """(distance km, lon, lat) of the point of a track (any geometry in lon/lat) nearest the box."""
    fwd, back = _to_km(poly)
    line_km = affine_transform(line, fwd)
    best = None
    for c in wrap_copies(poly):
        c_km = affine_transform(c, fwd)
        d = c_km.distance(line_km)
        if best is None or d < best[0]:
            best = (d, nearest_points(line_km, c_km)[0])
    pt = affine_transform(best[1], back)
    return best[0], pt.x, pt.y


def _frame(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=COLUMNS)
    return df.sort_values("date", ascending=False, kind="stable").reset_index(drop=True)


def _cat(kt: float) -> str:
    c = category_from_wind(kt)
    return f"Cat {c}" if c else "tropical storm" if kt >= 34 else "depression"


def cyclone_near_misses(in_box: pd.DataFrame, widened: pd.DataFrame, tracks: pd.DataFrame, triggered_ids,
                        threshold_kt: float, poly: BaseGeometry, start: int, end: int,
                        near_kt: float = config.NEAR_MISS_KT, tropical_only: bool = True) -> pd.DataFrame:
    """`in_box` and `widened` are geometry.crossings() for the box and for widen(box), with the same
    `tropical_only`; `tracks` the fixes (only the candidate storms are used); `triggered_ids` the storms that paid.
    `threshold_kt` is the lowest tier. Closest approach is measured on the eligible track only."""
    done = set(triggered_ids)
    rows = []
    for r in widened[widened.year.between(start, end)].itertuples():
        if r.storm_id in done or not r.max_wind_in_box >= threshold_kt:
            continue
        if distance_km(poly, r.max_wind_lon, r.max_wind_lat) <= 0:
            continue  # strongest point is in the box but didn't pay: only possible with other filters
        d, lon, lat = closest_approach(poly, eligible_track(tracks[tracks.storm_id == r.storm_id], tropical_only))
        done.add(r.storm_id)
        where = f"passed {d:.0f} km from the box" if d > 0 else "entered the box weaker"
        rows.append(dict(event_id=r.storm_id, name=r.name.title(), date=r.max_wind_time, year=r.year, kind=OUTSIDE,
                         intensity=r.max_wind_in_box, lon=lon, lat=lat, distance_km=d,
                         detail=f"{_cat(r.max_wind_in_box)} ({r.max_wind_in_box:.0f} kt) near the box; {where}"))
    for r in in_box[in_box.year.between(start, end)].itertuples():
        if r.storm_id in done or not threshold_kt - near_kt <= r.max_wind_in_box < threshold_kt:
            continue
        short = threshold_kt - r.max_wind_in_box
        rows.append(dict(event_id=r.storm_id, name=r.name.title(), date=r.max_wind_time, year=r.year,
                         kind=JUST_BELOW, intensity=r.max_wind_in_box, lon=r.max_wind_lon, lat=r.max_wind_lat,
                         distance_km=0.0,
                         detail=f"{r.max_wind_in_box:.0f} kt in the box, {short:.0f} kt short of {threshold_kt:.0f} kt"))
    return _frame(rows)


def quake_near_misses(widened: pd.DataFrame, in_box_any_depth: pd.DataFrame, triggered_ids, threshold: float,
                      max_depth_km: float, poly: BaseGeometry, start: int, end: int,
                      near_mag: float = config.NEAR_MISS_MAG) -> pd.DataFrame:
    """`widened` is geometry.quake_crossings() for widen(box) with the depth limit; `in_box_any_depth` the same
    for the box itself without one. `threshold` is the lowest magnitude tier."""
    done = set(triggered_ids)
    in_box = set(in_box_any_depth["id"])
    rows = []

    def add(r, kind, detail, d=0.0):
        done.add(r.id)
        rows.append(dict(event_id=r.id, name=r.place, date=r.time, year=r.time.year, kind=kind, intensity=r.mag,
                         lon=r.lon, lat=r.lat, distance_km=d, detail=detail))

    w = widened[widened.time.dt.year.between(start, end)]
    for r in w[(w.mag >= threshold) & ~w.id.isin(in_box)].itertuples():
        d = distance_km(poly, r.lon, r.lat)
        add(r, OUTSIDE, f"M{r.mag:.1f} {d:.0f} km outside the box", d)
    b = in_box_any_depth[in_box_any_depth.time.dt.year.between(start, end)]
    deep = ~(b.depth_km <= max_depth_km)  # unknown depth fails the limit
    for r in b[deep & (b.mag >= threshold)].itertuples():
        if r.id not in done:
            depth = "unknown depth" if pd.isna(r.depth_km) else f"{r.depth_km:.0f} km deep"
            add(r, TOO_DEEP, f"M{r.mag:.1f}, {depth}; the limit is {max_depth_km:g} km")
    for r in b[~deep & (b.mag >= threshold - near_mag) & (b.mag < threshold)].itertuples():
        if r.id not in done:
            digits = 1 if threshold - r.mag >= 0.05 else 2  # M6.96 must not read as "M7.0, 0.0 short"
            add(r, JUST_BELOW, f"M{r.mag:.{digits}f}, {threshold - r.mag:.{digits}f} short of M{threshold:g}")
    return _frame(rows)


def lowest_threshold(tiers) -> float:
    return float(np.min([t for t, _ in tiers]))

