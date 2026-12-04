"""Hurricane track × polygon crossing.

Convention: all coordinates are (lon, lat). Polygons are Shapely geometries in
plain lon/lat degrees (planar; fine away from the antimeridian and poles).

Method (see METHODOLOGY.md §3)
------------------------------
Between consecutive fixes, position (lon, lat) and wind are interpolated
linearly in time. Each segment is clipped exactly against the polygon, giving
the fraction intervals [a, b] of the segment that lie inside. Because wind is
linear along a segment, its maximum over any interval is at one of the
interval's endpoints, so evaluating the endpoints gives the *exact* max wind
inside the box. This is the limit of the plan's "densify every 15 minutes"
approach and cannot miss a short corner clip between samples.

Status between fixes: each interpolated point takes the status of the nearer
fix in time (first half of a segment → start fix, second half → end fix).
With tropical_only=True, only portions with a tropical status count.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import shapely
import shapely.affinity
import shapely.geometry
from shapely.geometry import LineString, Point
from shapely.geometry.base import BaseGeometry

from src import config

RESULT_COLUMNS = [
    "storm_id", "name", "year", "max_wind_in_box", "max_wind_time",
    "max_wind_lon", "max_wind_lat", "entry_time", "entry_lon", "entry_lat",
    "status_in_box", "landfall_in_box", "lifetime_max_wind",
]


def _empty_result() -> dict:
    return dict(
        triggered_geometry=False, max_wind_in_box=np.nan, max_wind_time=pd.NaT,
        max_wind_point=None, entry_time=pd.NaT, entry_point=None,
        status_in_box=None, landfall_in_box=False,
    )


def _parts(geom: BaseGeometry):
    if geom.is_empty:
        return []
    if hasattr(geom, "geoms"):
        out = []
        for g in geom.geoms:
            out.extend(_parts(g))
        return out
    return [geom]


def wrap_copies(polygon: BaseGeometry) -> list[BaseGeometry]:
    """The polygon and its copies shifted by ±360° of longitude.

    Tracks and boxes near the antimeridian can be written either way: IBTrACS
    keeps a track continuous (182°E rather than −178°), a quake feed uses
    −180..180, and a drawn box may extend past ±180. Testing against all three
    copies makes those agree. Away from ±180 the extra copies never match."""
    return [polygon, shapely.affinity.translate(polygon, xoff=360.0),
            shapely.affinity.translate(polygon, xoff=-360.0)]


def wrapped(polygon: BaseGeometry) -> BaseGeometry:
    return shapely.unary_union(wrap_copies(polygon))


def _inside_intervals(line: LineString, polygon: BaseGeometry) -> list[tuple[float, float]]:
    """Fraction intervals [a, b] (0..1 along `line`) lying inside/on the polygon."""
    out = []
    for part in _parts(line.intersection(polygon)):
        fr = [line.project(Point(c), normalized=True) for c in part.coords]
        out.append((min(fr), max(fr)))
    return out


def storm_crossing(fixes: pd.DataFrame, polygon: BaseGeometry, tropical_only: bool = True,
                   _prewrapped: bool = False) -> dict:
    """Crossing result for one storm.

    Returns dict with: triggered_geometry, max_wind_in_box, max_wind_time,
    max_wind_point (lon, lat), entry_time, entry_point (lon, lat),
    status_in_box (status at the max-wind point), landfall_in_box.
    `triggered_geometry` means the (eligible part of the) track touches the
    polygon; whether it pays is decided in triggers.py.
    """
    f = fixes.sort_values("datetime", kind="stable")
    lon = f["lon"].to_numpy(float)
    lat = f["lat"].to_numpy(float)
    wind = f["wind_kt"].to_numpy(float)
    status = f["status"].astype(str).to_numpy()
    rid = f["record_id"].astype(str).to_numpy() if "record_id" in f else np.full(len(f), "")
    t_ns = f["datetime"].to_numpy("datetime64[ns]").astype("int64").astype(float)
    n = len(f)
    res = _empty_result()
    if n == 0:
        return res

    if not _prewrapped:  # crossings() wraps and prepares once for all storms
        polygon = wrapped(polygon)
        shapely.prepare(polygon)
    ok = np.ones(n, bool) if not tropical_only else np.isin(status, list(config.TROPICAL_STATUSES))

    # candidate points: (time_ns, lon, lat, wind, status)
    cands: list[tuple[float, float, float, float, str]] = []

    def add(i: int, frac: float, st: str) -> None:
        j = min(i + 1, n - 1)
        if frac == 0.0:
            w = wind[i]
        elif frac == 1.0:
            w = wind[j]
        else:
            w = wind[i] + frac * (wind[j] - wind[i])
        cands.append((
            t_ns[i] + frac * (t_ns[j] - t_ns[i]),
            lon[i] + frac * (lon[j] - lon[i]),
            lat[i] + frac * (lat[j] - lat[i]),
            w, st,
        ))

    if n == 1:
        if ok[0] and polygon.covers(Point(lon[0], lat[0])):
            add(0, 0.0, status[0])
    else:
        lines = shapely.linestrings(np.stack([
            np.column_stack([lon[:-1], lat[:-1]]),
            np.column_stack([lon[1:], lat[1:]]),
        ], axis=1))
        hit = shapely.intersects(lines, polygon)
        for i in np.flatnonzero(hit & (ok[:-1] | ok[1:])):
            line = lines[i]
            if line.length == 0:
                intervals = [(0.0, 1.0)]
            else:
                intervals = _inside_intervals(line, polygon)
            for a, b in intervals:
                # first half [0, 0.5) belongs to the start fix's status
                if ok[i] and a < 0.5:
                    add(i, a, status[i])
                    add(i, min(b, 0.5), status[i])
                # second half [0.5, 1] belongs to the end fix's status
                if ok[i + 1] and b >= 0.5:
                    add(i, max(a, 0.5), status[i + 1])
                    add(i, b, status[i + 1])

    if not cands:
        return res

    c = np.array([(x[0], x[1], x[2], x[3]) for x in cands])
    first = int(np.argmin(c[:, 0]))
    res.update(
        triggered_geometry=True,
        entry_time=_ts(c[first, 0]),
        entry_point=(float(c[first, 1]), float(c[first, 2])),
    )
    if np.isfinite(c[:, 3]).any():
        k = int(np.nanargmax(c[:, 3]))
        res.update(
            max_wind_in_box=float(c[k, 3]),
            max_wind_time=_ts(c[k, 0]),
            max_wind_point=(float(c[k, 1]), float(c[k, 2])),
            status_in_box=cands[k][4],
        )
    else:
        res["status_in_box"] = cands[first][4]

    is_l = rid == "L"
    if is_l.any():
        res["landfall_in_box"] = bool(any(
            polygon.covers(Point(lon[i], lat[i])) for i in np.flatnonzero(is_l & ok)
        ))
    return res


def _ts(ns: float) -> pd.Timestamp:
    # round to the second to avoid float noise (e.g. 1:59:59.999999)
    return pd.Timestamp(int(round(ns / 1e9)), unit="s", tz="UTC")


def crossings(
    tracks: pd.DataFrame,
    polygon: BaseGeometry,
    tropical_only: bool = True,
    storms: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """All storms whose (eligible) track touches the polygon, one row each.

    `storms` is the per-storm bbox table (hurdat_atl_storms.parquet); if not
    given it is computed from `tracks`. Storms whose bbox misses the polygon's
    bbox are skipped before any Shapely work.

    `year` is the year of the in-box maximum wind (falls back to entry time),
    so a storm straddling New Year is counted in the year it hit the box.
    """
    if storms is None:
        storms = tracks.groupby("storm_id").agg(
            min_lon=("lon", "min"), max_lon=("lon", "max"),
            min_lat=("lat", "min"), max_lat=("lat", "max"),
        ).reset_index()
    hit = np.zeros(len(storms), bool)
    for copy in wrap_copies(polygon):
        minx, miny, maxx, maxy = copy.bounds
        hit |= ((storms.max_lon >= minx) & (storms.min_lon <= maxx)
                & (storms.max_lat >= miny) & (storms.min_lat <= maxy)).to_numpy()
    cand = storms.loc[hit, "storm_id"]
    sub = tracks[tracks["storm_id"].isin(cand)]

    rows = []
    poly_w = wrapped(polygon)
    shapely.prepare(poly_w)
    for sid, fx in sub.groupby("storm_id", sort=True):
        r = storm_crossing(fx, poly_w, tropical_only=tropical_only, _prewrapped=True)
        if not r["triggered_geometry"]:
            continue
        when = r["max_wind_time"] if pd.notna(r["max_wind_time"]) else r["entry_time"]
        mp = r["max_wind_point"] or (np.nan, np.nan)
        rows.append(dict(
            storm_id=sid,
            name=fx["name"].iloc[0],
            year=int(when.year),
            max_wind_in_box=r["max_wind_in_box"],
            max_wind_time=r["max_wind_time"],
            max_wind_lon=mp[0], max_wind_lat=mp[1],
            entry_time=r["entry_time"],
            entry_lon=r["entry_point"][0], entry_lat=r["entry_point"][1],
            status_in_box=r["status_in_box"],
            landfall_in_box=r["landfall_in_box"],
            lifetime_max_wind=float(fx["wind_kt"].max()),
        ))
    return pd.DataFrame(rows, columns=RESULT_COLUMNS)


def polygon_from_geojson(obj) -> BaseGeometry | None:
    """Polygon from a GeoJSON Feature or geometry (coordinates are [lon, lat]).

    Repairs self-intersections, shifts shapes drawn on a repeated world copy
    back into [-180, 180], and returns None for anything without area.
    """
    if not obj:
        return None
    geom = obj.get("geometry", obj) if isinstance(obj, dict) else None
    if not geom or geom.get("type") not in ("Polygon", "MultiPolygon"):
        return None
    try:
        poly = shapely.geometry.shape(geom)
    except Exception:
        return None
    minx, _, maxx, _ = poly.bounds
    shift = -360.0 * np.floor((((minx + maxx) / 2) + 180.0) / 360.0)
    if shift:
        poly = shapely.affinity.translate(poly, xoff=shift)
    if not poly.is_valid:
        poly = shapely.make_valid(poly)
        polys = [g for g in _parts(poly) if g.geom_type == "Polygon"]
        poly = shapely.unary_union(polys) if polys else None
    if poly is None or poly.is_empty or poly.area <= 0:
        return None
    return poly


def quake_crossings(
    quakes: pd.DataFrame,
    polygon: BaseGeometry,
    max_depth_km: float | None = None,
) -> pd.DataFrame:
    """Earthquakes whose epicenter is inside (or on the edge of) the polygon
    and, if `max_depth_km` is given, whose hypocenter depth is ≤ it.
    Events with unknown depth fail a depth limit."""
    if len(quakes) == 0:
        return quakes.copy()
    q = quakes if max_depth_km is None else quakes[quakes.depth_km <= max_depth_km]
    keep = np.zeros(len(q), bool)
    for copy in wrap_copies(polygon):
        minx, miny, maxx, maxy = copy.bounds
        near = (q.lon.between(minx, maxx) & q.lat.between(miny, maxy)).to_numpy()
        if near.any():
            shapely.prepare(copy)
            sub = q[near]
            keep[np.flatnonzero(near)] |= shapely.covers(copy, shapely.points(sub.lon.to_numpy(), sub.lat.to_numpy()))
    return q[keep].copy()


def box_size_problem(poly: BaseGeometry) -> str | None:
    """Why a user-supplied box is refused, or None if it's acceptable."""
    n = sum(len(g.exterior.coords) - 1 for g in _parts(poly) if g.geom_type == "Polygon")
    if n > config.MAX_BOX_VERTICES:
        return f"That shape has {n} corners; the limit is {config.MAX_BOX_VERTICES}."
    if poly.area > config.MAX_BOX_AREA_DEG2:
        return (f"That box covers {poly.area:,.0f} square degrees; the limit is "
                f"{config.MAX_BOX_AREA_DEG2:,} (about 20° × 20°). Parametric boxes are regional; draw a smaller one.")
    return None


def polygon_to_param(poly: BaseGeometry, ndigits: int = 3) -> str:
    """Compact URL form of a polygon's exterior: 'lon,lat;lon,lat;…' (closing
    point dropped). For multipolygons, the largest part is kept."""
    if hasattr(poly, "geoms"):
        poly = max(poly.geoms, key=lambda g: g.area)
    pts = list(poly.exterior.coords)[:-1]
    return ";".join(f"{round(x, ndigits):g},{round(y, ndigits):g}" for x, y in pts)


def polygon_from_param(text: str) -> BaseGeometry | None:
    """Inverse of polygon_to_param; None for anything malformed or arealess."""
    try:
        if len(text) > 30 * config.MAX_BOX_VERTICES:  # refuse oversized input before parsing it
            return None
        pts = [tuple(float(v) for v in p.split(",")) for p in text.split(";") if p]
        if not 3 <= len(pts) <= config.MAX_BOX_VERTICES or any(len(p) != 2 for p in pts):
            return None
        if not all(np.isfinite(v) for p in pts for v in p) or any(abs(y) > 90 for _, y in pts):
            return None
        return polygon_from_geojson({"type": "Polygon", "coordinates": [[*pts, pts[0]]]})
    except (ValueError, AttributeError):
        return None
