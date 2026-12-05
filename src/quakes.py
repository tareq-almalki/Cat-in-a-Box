"""USGS earthquakes: the ComCat historical catalog and the real-time feed.

Parsing is pure. `http_get` and the functions that call it do network I/O: the
historical catalog is fetched only by scripts/build_data.py, the live feed only by the app.
"""
from __future__ import annotations

import io
import time
from collections.abc import Callable

import pandas as pd
import requests

from src import config

QUAKE_COLUMNS = ["id", "time", "lon", "lat", "depth_km", "mag", "mag_type", "place", "url"]
EVENT_PAGE = "https://earthquake.usgs.gov/earthquakes/eventpage/{id}"
USER_AGENT = {"User-Agent": "cat-in-a-box/0.1 (research; python-requests)"}

FEED_LEVELS = ["significant", "4.5", "2.5", "1.0", "all"]
FEED_PERIODS = ["hour", "day", "week", "month"]


def http_get(url: str, params: dict | None = None, timeout: int = 120, tries: int = 4) -> requests.Response:
    """GET with retries and exponential backoff."""
    for attempt in range(tries):
        try:
            r = requests.get(url, params=params, headers=USER_AGENT, timeout=timeout)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == tries - 1:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("unreachable")


def _tidy(df: pd.DataFrame) -> pd.DataFrame:
    df = df.reindex(columns=QUAKE_COLUMNS)
    return df.assign(
        id=df["id"].astype(str),
        time=pd.to_datetime(df["time"], utc=True),
        place=df["place"].fillna("").astype(str),
        mag_type=df["mag_type"].fillna("").astype(str),
        **{c: df[c].astype(float) for c in ("lon", "lat", "depth_km", "mag")},
    ).reset_index(drop=True)


def parse_comcat_csv(text: str) -> pd.DataFrame:
    """ComCat `format=csv` → QUAKE_COLUMNS."""
    raw = pd.read_csv(io.StringIO(text), dtype={"id": str, "place": str, "magType": str})
    df = raw.rename(columns={"longitude": "lon", "latitude": "lat", "depth": "depth_km", "magType": "mag_type"})
    df["time"] = pd.to_datetime(df["time"], utc=True, format="ISO8601")
    df["url"] = [EVENT_PAGE.format(id=i) for i in df["id"]]
    return _tidy(df)


def parse_feed_geojson(obj: dict) -> pd.DataFrame:
    """Real-time GeoJSON feed → QUAKE_COLUMNS. Keeps earthquakes with a magnitude; drops blasts etc."""
    rows = []
    for f in obj.get("features", []):
        p = f.get("properties") or {}
        if p.get("type", "earthquake") != "earthquake" or p.get("mag") is None:
            continue
        lon, lat, depth = (f["geometry"]["coordinates"] + [None])[:3]
        rows.append({
            "id": f.get("id"), "time": pd.Timestamp(p["time"], unit="ms", tz="UTC"),
            "lon": lon, "lat": lat, "depth_km": depth, "mag": p["mag"], "mag_type": p.get("magType"),
            "place": p.get("place"), "url": p.get("url") or EVENT_PAGE.format(id=f.get("id")),
        })
    return _tidy(pd.DataFrame(rows, columns=QUAKE_COLUMNS))


def plan_chunks(
    count: Callable[[pd.Timestamp, pd.Timestamp], int],
    start: pd.Timestamp,
    end: pd.Timestamp,
    limit: int = config.USGS_MAX_EVENTS_PER_QUERY,
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Halve [start, end) until `count` says every piece holds ≤ `limit` events."""
    if count(start, end) <= limit:
        return [(start, end)]
    mid = pd.Timestamp((start + (end - start) / 2).date())  # whole days keep the queries simple
    if not start < mid < end:
        raise RuntimeError(f"cannot split {start}–{end} below {limit} events")
    return plan_chunks(count, start, mid, limit) + plan_chunks(count, mid, end, limit)


def _query(start: pd.Timestamp, end: pd.Timestamp, min_mag: float) -> dict:
    return {"starttime": f"{start:%Y-%m-%d}", "endtime": f"{end:%Y-%m-%d}",
            "minmagnitude": min_mag, "eventtype": "earthquake"}


def comcat_count(start: pd.Timestamp, end: pd.Timestamp, min_mag: float) -> int:
    return int(http_get(config.USGS_COUNT_URL, _query(start, end, min_mag)).text.strip())


def comcat_csv(start: pd.Timestamp, end: pd.Timestamp, min_mag: float) -> str:
    params = {**_query(start, end, min_mag), "format": "csv", "orderby": "time-asc"}
    return http_get(config.USGS_QUERY_URL, params, timeout=300).text


def fetch_feed(level: str = "4.5", period: str = "week") -> tuple[pd.DataFrame, pd.Timestamp | None]:
    """Real-time USGS feed → (events, time USGS generated the feed)."""
    if level not in FEED_LEVELS or period not in FEED_PERIODS:
        raise ValueError(f"unknown feed {level}_{period}")
    obj = http_get(config.USGS_FEED_URL.format(level=level, period=period), timeout=60).json()
    generated = (obj.get("metadata") or {}).get("generated")
    return parse_feed_geojson(obj), (pd.Timestamp(generated, unit="ms", tz="UTC") if generated else None)
