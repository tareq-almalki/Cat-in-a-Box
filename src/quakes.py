"""USGS ComCat earthquakes: historical catalog query and the real-time feed.

Coordinates are (lon, lat). Parsing functions are pure; the two fetch
functions do network I/O. The historical catalog is fetched only by
scripts/build_data.py; the app only calls `fetch_feed` (real-time data
cannot be pre-built).
"""
from __future__ import annotations

import io
import time
from typing import Callable

import pandas as pd
import requests

from src import config

QUAKE_COLUMNS = ["id", "time", "lon", "lat", "depth_km", "mag", "mag_type", "place", "url"]
EVENT_PAGE = "https://earthquake.usgs.gov/earthquakes/eventpage/{id}"
UA = {"User-Agent": "cat-in-a-box/0.1 (research; python-requests)"}

FEED_LEVELS = ["significant", "4.5", "2.5", "1.0", "all"]
FEED_PERIODS = ["hour", "day", "week", "month"]


def _finish(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["place"] = df["place"].fillna("").astype(str)
    df["mag_type"] = df["mag_type"].fillna("").astype(str)
    df["id"] = df["id"].astype(str)
    for c in ("lon", "lat", "depth_km", "mag"):
        df[c] = df[c].astype(float)
    return df[QUAKE_COLUMNS].reset_index(drop=True)


def parse_comcat_csv(text: str) -> pd.DataFrame:
    """ComCat fdsnws `format=csv` → QUAKE_COLUMNS."""
    raw = pd.read_csv(io.StringIO(text), dtype={"id": str, "place": str, "magType": str})
    df = pd.DataFrame({
        "id": raw["id"],
        "time": pd.to_datetime(raw["time"], utc=True, format="ISO8601"),
        "lon": raw["longitude"],
        "lat": raw["latitude"],
        "depth_km": raw["depth"],
        "mag": raw["mag"],
        "mag_type": raw["magType"],
        "place": raw["place"],
    })
    df["url"] = [EVENT_PAGE.format(id=i) for i in df["id"]]
    return _finish(df)


def parse_feed_geojson(obj: dict) -> pd.DataFrame:
    """USGS real-time GeoJSON summary feed → QUAKE_COLUMNS (earthquakes with a
    magnitude only; blasts and other event types are dropped)."""
    rows = []
    for f in obj.get("features", []):
        p = f.get("properties") or {}
        if p.get("type", "earthquake") != "earthquake" or p.get("mag") is None:
            continue
        lon, lat, depth = (f["geometry"]["coordinates"] + [None])[:3]
        rows.append(dict(
            id=f.get("id"), time=pd.Timestamp(p["time"], unit="ms", tz="UTC"),
            lon=lon, lat=lat, depth_km=depth, mag=p["mag"], mag_type=p.get("magType"),
            place=p.get("place"), url=p.get("url") or EVENT_PAGE.format(id=f.get("id")),
        ))
    if not rows:
        return pd.DataFrame({c: pd.Series(dtype="float64" if c in ("lon", "lat", "depth_km", "mag") else
                                          "datetime64[ns, UTC]" if c == "time" else "object")
                             for c in QUAKE_COLUMNS})
    return _finish(pd.DataFrame(rows))


def plan_chunks(
    count: Callable[[pd.Timestamp, pd.Timestamp], int],
    start: pd.Timestamp,
    end: pd.Timestamp,
    limit: int = config.USGS_MAX_EVENTS_PER_QUERY,
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Split [start, end) by halving time until every piece has ≤ `limit`
    events according to `count`. Guards against the API's silent 20k cap."""
    if count(start, end) <= limit:
        return [(start, end)]
    mid = start + (end - start) / 2
    mid = pd.Timestamp(mid.date())  # whole days keep query strings simple
    if mid <= start or mid >= end:
        raise RuntimeError(f"cannot split {start}–{end} below {limit} events")
    return plan_chunks(count, start, mid, limit) + plan_chunks(count, mid, end, limit)


# --- network --------------------------------------------------------------------
def _get(url: str, params: dict | None = None, timeout: int = 120) -> requests.Response:
    for attempt in range(4):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def _query_params(start: pd.Timestamp, end: pd.Timestamp, min_mag: float) -> dict:
    return {
        "starttime": start.strftime("%Y-%m-%d"), "endtime": end.strftime("%Y-%m-%d"),
        "minmagnitude": min_mag, "eventtype": "earthquake",
    }


def comcat_count(start: pd.Timestamp, end: pd.Timestamp, min_mag: float) -> int:
    url = config.USGS_QUERY_URL.replace("/query", "/count")
    return int(_get(url, _query_params(start, end, min_mag)).text.strip())


def comcat_csv(start: pd.Timestamp, end: pd.Timestamp, min_mag: float) -> str:
    params = {**_query_params(start, end, min_mag), "format": "csv", "orderby": "time-asc"}
    return _get(config.USGS_QUERY_URL, params, timeout=300).text


def fetch_feed(level: str = "4.5", period: str = "week") -> tuple[pd.DataFrame, pd.Timestamp | None]:
    """Real-time USGS feed → (events, time the feed was generated)."""
    if level not in FEED_LEVELS or period not in FEED_PERIODS:
        raise ValueError(f"unknown feed {level}_{period}")
    obj = _get(config.USGS_FEED_URL.format(level=level, period=period), timeout=60).json()
    gen = (obj.get("metadata") or {}).get("generated")
    return parse_feed_geojson(obj), (pd.Timestamp(gen, unit="ms", tz="UTC") if gen else None)
