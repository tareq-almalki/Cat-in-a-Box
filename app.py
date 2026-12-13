"""Cat-in-a-Box: parametric trigger explorer (Streamlit).

Everything in src/ uses (lon, lat). This file is the only place that converts to
folium's (lat, lon): see ll() and rings_ll().
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from html import escape
from pathlib import Path

import folium
import numpy as np
import pandas as pd
import shapely
import streamlit as st
from folium.plugins import Draw
from streamlit_folium import st_folium

from src import config, explain
from src.challenges import CHALLENGES, CHALLENGES_BY_KEY, View
from src import quakes as qk
from src.geometry import (
    box_size_problem, crossings, polygon_from_geojson, polygon_from_param, polygon_to_param, quake_crossings,
)
from src.glossary import GLOSSARY
from src.lessons import LESSONS, LESSONS_BY_KEY
from src.nearmiss import OUTSIDE, cyclone_near_misses, quake_near_misses, widen
from src.live import (
    STATUS_BELOW, STATUS_ORDER, STATUS_OUTSIDE, STATUS_TRIGGERS, SavedBox, check_live, default_saved_boxes,
)
from src.predict import GUESSES, INSIDE, feedback
from src.presets import presets_for
from src.replay import describe, moments, sample
from src.stats import annual_payouts, sensitivity, summarize
from src.triggers import Ladder, apply_quake_trigger, apply_trigger, category_ladder

st.set_page_config(page_title="Cat-in-a-Box: parametric trigger explorer", layout="wide")

CUSTOM = "Custom — draw on map"
HURRICANE, EARTHQUAKE = "Hurricane", "Earthquake"
TRACK_DATA = {"Atlantic (HURDAT2)": "hurdat", "Global (IBTrACS)": "ibtracs"}
# One-hue ordinal ramp, checked for even lightness steps and ≥ 2:1 contrast on white.
CAT_COLORS = {1: "#84b9f3", 2: "#519ced", 3: "#257de0", 4: "#1b64be", 5: "#0e3d7e"}
QUAKE_COLOR = "#1b64be"
BELOW_COLOR = "#a8a8a8"
NEAR_COLOR = "#d97706"  # amber: near misses, distinct from the blue ramp
BOX_COLOR = "#191919"
TEXT_SECONDARY = "#666666"
# Status colours mark live state only, and always appear next to a text label.
STATUS_COLORS = {STATUS_TRIGGERS: "#dc3c3d", STATUS_BELOW: "#fbb315", STATUS_OUTSIDE: "#a8a8a8"}
TILES = "Esri.WorldGrayCanvas"
FEED_LEVEL_LABELS = {"significant": "Significant", "4.5": "M4.5+", "2.5": "M2.5+", "1.0": "M1.0+", "all": "All"}

pct = "{:.1%}".format


# --- (lon, lat) → (lat, lon) ---------------------------------------------------------
def ll(lon: float, lat: float) -> tuple[float, float]:
    return (lat, lon)


def rings_ll(poly) -> list[list[tuple[float, float]]]:
    return [[ll(x, y) for x, y in p.exterior.coords] for p in getattr(poly, "geoms", [poly])]


def view_for(poly) -> tuple[tuple[float, float], int]:
    minx, miny, maxx, maxy = poly.bounds
    extent = max(maxx - minx, (maxy - miny) * 1.3, 0.05)
    return ll((minx + maxx) / 2, (miny + maxy) / 2), int(np.clip(round(math.log2(360 / extent)) - 1, 3, 10))


def quake_radius(mag: float) -> float:
    return float(np.clip(3 + (mag - 5) * 3, 3, 16))


def add_box(poly, group: folium.FeatureGroup, tooltip: str | None = None) -> folium.FeatureGroup:
    for ring in rings_ll(poly):
        folium.Polygon(ring, color=BOX_COLOR, weight=2, dash_array="6 4", fill=True, fill_opacity=0.04,
                       tooltip=tooltip).add_to(group)
    return group


# --- Data -------------------------------------------------------------------------------
TRACK_FILES = {
    "hurdat": (config.HURDAT_ATL_PARQUET, config.HURDAT_ATL_STORMS_PARQUET),
    "ibtracs": (config.IBTRACS_PARQUET, config.IBTRACS_STORMS_PARQUET),
}


@st.cache_data(show_spinner="Loading cyclone tracks…")
def load_tracks(dataset: str) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    tracks_path, storms_path = TRACK_FILES[dataset]
    return (pd.read_parquet(tracks_path), pd.read_parquet(storms_path)) if tracks_path.exists() else None


@st.cache_data(show_spinner="Loading the earthquake catalog…")
def load_quakes() -> pd.DataFrame | None:
    return pd.read_parquet(config.QUAKES_PARQUET) if config.QUAKES_PARQUET.exists() else None


@st.cache_data(show_spinner="Finding storms that crossed the box…", max_entries=64)
def cached_crossings(poly_wkt: str, tropical_only: bool, dataset: str) -> pd.DataFrame:
    tracks, storms = load_tracks(dataset)
    return crossings(tracks, shapely.from_wkt(poly_wkt), tropical_only=tropical_only, storms=storms)


@st.cache_data(show_spinner="Finding earthquakes in the box…", max_entries=64)
def cached_quake_hits(poly_wkt: str, max_depth_km: float | None) -> pd.DataFrame:
    return quake_crossings(load_quakes(), shapely.from_wkt(poly_wkt), max_depth_km=max_depth_km)


@st.cache_data(show_spinner="Looking for near misses…", max_entries=64)
def cached_near_misses(poly_wkt: str, dataset: str, tropical_only: bool, max_depth_km: float | None,
                       threshold: float, triggered: tuple[str, ...], start: int, end: int) -> pd.DataFrame:
    poly = shapely.from_wkt(poly_wkt)
    wide = widen(poly, config.NEAR_MISS_KM).wkt
    if dataset == "quakes":
        return quake_near_misses(cached_quake_hits(wide, max_depth_km), cached_quake_hits(poly_wkt, None),
                                 triggered, threshold, max_depth_km, poly, start, end)
    tracks, _ = load_tracks(dataset)
    return cyclone_near_misses(cached_crossings(poly_wkt, tropical_only, dataset),
                               cached_crossings(wide, tropical_only, dataset), tracks, triggered, threshold, poly,
                               start, end, tropical_only=tropical_only)


@st.cache_data(max_entries=4)
def track_lines(dataset: str, storm_ids: tuple[str, ...]) -> dict[str, list[tuple[float, float]]]:
    tracks, _ = load_tracks(dataset)
    sub = tracks[tracks.storm_id.isin(storm_ids)]
    return {sid: [ll(x, y) for x, y in zip(g.lon, g.lat, strict=True)] for sid, g in sub.groupby("storm_id")}


@st.cache_data(ttl="5m", show_spinner="Fetching the USGS feed…", max_entries=20)
def live_feed(level: str, period: str) -> tuple[pd.DataFrame, pd.Timestamp | None, pd.Timestamp]:
    feed, generated = qk.fetch_feed(level, period)
    return feed, generated, pd.Timestamp.now(tz="UTC")


def report_url(storm_id: str, name: str, year: int) -> str | None:
    """NHC Tropical Cyclone Report PDF. The URL pattern holds for named storms from 1995."""
    if year < 1995 or not name or name.upper().startswith("UNNAMED"):
        return None
    return f"https://www.nhc.noaa.gov/data/tcr/{storm_id}_{name.title()}.pdf"


@dataclass(frozen=True)
class Dataset:
    key: str
    box_key: str          # widget key of the box selectbox, also its URL parameter
    start_key: str
    first: int            # earliest selectable start year
    end: int              # last complete year in the data
    default_start: int
    sensitivity_years: tuple[int, ...]
    start_help: str
    caveat: str           # shown under the sensitivity table
    view: tuple[tuple[float, float], int]  # map centre and zoom before a box is chosen


hurdat, ibtracs, catalog = load_tracks("hurdat"), load_tracks("ibtracs"), load_quakes()
# IBTrACS and the quake catalog run to the build date, so the current year is incomplete.
DATASETS = {
    "hurdat": Dataset(
        "hurdat", "box_Hurricane", "start_Hurricane",
        int(hurdat[0].year.min()), int(hurdat[0].year.max()), config.DEFAULT_START_YEAR,
        config.SENSITIVITY_START_YEARS, "Routine satellite coverage starts around 1966.",
        "Earlier start years add history but also the pre-satellite era, when storms that stayed at sea went "
        "unrecorded and intensities were rougher. Rates also drift with multidecadal cycles.",
        ((24, -75), 4)),
    "ibtracs": Dataset(
        "ibtracs", "box_Hurricane_global", "start_Hurricane_global",
        config.IBTRACS_FIRST_YEAR, int(ibtracs[0].datetime.max().year) - 1 if ibtracs else 2025,
        config.IBTRACS_DEFAULT_START_YEAR, config.IBTRACS_SENSITIVITY_START_YEARS,
        "USA-agency winds are sparse before the satellite era, most of all in the Southern Hemisphere.",
        "Outside the Atlantic, USA-agency winds are sparse before the satellite era (before about 1980 in the "
        "Southern Hemisphere). A storm with no recorded wind never triggers, so early windows understate the rate.",
        ((15, 140), 3)),
    "quakes": Dataset(
        "quakes", "box_Earthquake", "start_Earthquake",
        int(config.QUAKE_CATALOG_START[:4]), int(catalog.time.max().year) - 1 if catalog is not None else 2025,
        config.QUAKE_DEFAULT_START_YEAR, config.QUAKE_SENSITIVITY_START_YEARS,
        "The M5+ catalog is close to complete for M7+ from 1900 and for M6+ from the 1960s.",
        "Earlier start years add history, but before the 1960s the catalog reliably holds only the larger "
        "(about M7+) events, and early magnitudes and depths are less certain.",
        ((25, 140), 3)),
}


# --- Session state and shared links ---------------------------------------------------------
ss = st.session_state
ss.setdefault("drawn_wkt", None)
ss.setdefault("saved_boxes", default_saved_boxes())
ss.setdefault("lesson", None)          # key of the lesson that last opened the Explorer
ss.setdefault("lessons_opened", set())
ss.setdefault("challenge", None)       # key of the active design challenge
ss.setdefault("challenges_done", set())
ss.setdefault("guesses", {})           # view signature → the guess made before revealing it
if pending := ss.pop("switch_to_custom", None):
    ss[pending] = CUSTOM  # a box selectbox key; must be set before that widget is created
if ss.drawn_wkt is None and (shared := st.query_params.get("poly")):
    restored = polygon_from_param(shared)
    ss.drawn_wkt = restored.wkt if restored is not None else None


def save_box(box: SavedBox, name_key: str) -> None:
    name = (ss.get(name_key) or box.name).strip()[:60]
    others = [b for b in ss.saved_boxes if b.name != name]
    if len(others) >= config.MAX_SAVED_BOXES:
        st.toast(f"You can keep up to {config.MAX_SAVED_BOXES} boxes. Remove one in the Live Quakes tab first.",
                 icon=":material/block:")
        return
    ss.saved_boxes = [*others, SavedBox(name, box.peril, box.wkt, box.tiers, box.max_depth_km)]
    st.toast(f"Saved “{name}”. The Live Quakes tab now checks new earthquakes against it.",
             icon=":material/bookmark_added:")


# Payout ladder editor, one per peril. Its rows are also kept in the URL as "threshold:payout%,…".
LADDER_EDITORS = {
    HURRICANE: {"column": "Category", "rows": [3, 4, 5], "editor_key": "ladder_hu", "param": "lad_hu",
                "config": st.column_config.NumberColumn(min_value=1, max_value=5, step=1, required=True),
                "build": lambda rows: category_ladder({int(t): p for t, p in rows})},
    EARTHQUAKE: {"column": "Magnitude", "rows": [7.0, 7.5, 8.0], "editor_key": "ladder_eq", "param": "lad_eq",
                 "config": st.column_config.NumberColumn(min_value=5.0, max_value=9.5, step=0.1, format="%.1f",
                                                         required=True),
                 "build": Ladder},
}


def ladder_from_url(text: str | None, column: str) -> pd.DataFrame | None:
    """'3:25,4:50,5:100' → editor rows, or None if missing, malformed or too long."""
    try:
        pairs = [x.split(":") for x in text.split(",")] if text and len(text) < 200 else []
        if not 0 < len(pairs) <= config.MAX_LADDER_TIERS:
            return None
        return pd.DataFrame({column: [float(a) for a, _ in pairs], "Payout %": [float(b) for _, b in pairs]})
    except ValueError:
        return None


def ladder_editor(peril: str) -> Ladder:
    spec = LADDER_EDITORS[peril]
    col = spec["column"]
    init_key = f"{spec['param']}_init"
    if init_key not in ss:  # read a shared link once; after that the editor keeps its own state
        ss[init_key] = ladder_from_url(st.query_params.get(spec["param"]), col)
    initial = ss[init_key]
    if initial is None:
        initial = pd.DataFrame({col: spec["rows"], "Payout %": [25.0, 50.0, 100.0]})
    tiers = st.data_editor(
        initial, num_rows="dynamic", hide_index=True, key=spec["editor_key"],
        column_config={col: spec["config"],
                       "Payout %": st.column_config.NumberColumn(min_value=1, max_value=100, step=1, required=True)},
    ).dropna()
    try:
        if tiers[col].duplicated().any():
            raise ValueError(f"each {col.lower()} can appear only once")
        ladder = spec["build"]([(t, p / 100) for t, p in zip(tiers[col], tiers["Payout %"], strict=True)])
    except (ValueError, KeyError) as e:  # KeyError: a category outside 1–5 from a shared link
        st.error(f"Ladder: {e}")
        st.stop()
    st.query_params[spec["param"]] = ",".join(f"{t:g}:{p:g}" for t, p in zip(tiers[col], tiers["Payout %"],
                                                                              strict=True))
    st.caption("An event pays the payout of the highest tier it reaches.")
    return ladder


# --- Sidebar -----------------------------------------------------------------------------------
with st.sidebar:
    st.header("Trigger")
    peril = st.segmented_control("Peril", [HURRICANE, EARTHQUAKE], default=HURRICANE, key="peril", required=True,
                                 bind="query-params")
    is_hu = peril == HURRICANE
    if is_hu:
        track_label = st.segmented_control(
            "Track data", list(TRACK_DATA), default="Atlantic (HURDAT2)", key="hu_data", required=True,
            bind="query-params", help="NOAA HURDAT2 for the North Atlantic; IBTrACS with USA-agency 1-minute "
                                      "winds for every other basin.")
        ds = DATASETS[TRACK_DATA[track_label]]
    else:
        ds = DATASETS["quakes"]

    presets = {p.name: p for p in (presets_for("hurricane", ds.key) if is_hu else presets_for("earthquake"))}
    choice = st.selectbox("Box", [*presets, CUSTOM], key=ds.box_key, bind="query-params",
                          help="Pick a preset, or draw a rectangle or polygon on the map.")
    if choice == CUSTOM and ss.drawn_wkt:
        st.query_params["poly"] = polygon_to_param(shapely.from_wkt(ss.drawn_wkt))
    else:
        st.query_params.pop("poly", None)

    mode = st.segmented_control("Payout", ["Simple (100%)", "Ladder"], default="Simple (100%)",
                                key=f"mode_{peril}", required=True, bind="query-params")
    max_depth = None
    if mode == "Ladder":
        ladder = ladder_editor(peril)
    elif is_hu:
        min_cat = st.select_slider("Minimum Saffir-Simpson category", options=[1, 2, 3, 4, 5], value=3,
                                   key="min_cat", bind="query-params")
        ladder = category_ladder({min_cat: 1.0})
        kt = config.SAFFIR_SIMPSON_KT[min_cat]
        st.caption(f"Pays 100% if the maximum wind in the box is at least {kt} kt ({kt * config.KT_TO_MPH:.0f} mph).")
    else:
        min_mag = st.slider("Minimum magnitude", 5.0, 9.5, config.QUAKE_DEFAULT_MIN_MAG, 0.1, key="min_mag",
                            format="M%.1f", bind="query-params")
        ladder = Ladder([(min_mag, 1.0)])
        st.caption(f"Pays 100% for an earthquake of M{min_mag:.1f} or more.")
    if not is_hu:
        max_depth = st.slider("Maximum depth (km)", 10, 700, config.QUAKE_DEFAULT_MAX_DEPTH_KM, 10, key="max_depth",
                              bind="query-params", help="Deep earthquakes shake the surface far less. 700 km means "
                                                        "no limit.")

    start_year = st.slider("Start year", ds.first, ds.end - 1, ds.default_start, key=ds.start_key,
                           bind="query-params",
                           help=f"The window runs to {ds.end}, the last complete year in the data. {ds.start_help}")
    tropical_only = not is_hu or st.toggle(
        "Tropical phases only", value=True, key="tropical_only", bind="query-params",
        help="Ignore the parts of a track where it is extratropical or a remnant low (EX, LO, WV, DB).")
    show_below = st.toggle("Show events in the box that didn't trigger", value=True, key="show_below",
                           bind="query-params")
    guess_first = st.toggle("Guess first", value=False, key="guess_first", bind="query-params",
                            help="Hide the results until you guess how often this trigger is hit.")
    show_near = st.toggle("Show near misses", value=True, key="show_near", bind="query-params",
                          help=f"Events that came close: strong enough within {config.NEAR_MISS_KM} km of the box, "
                               "just below the threshold, or (earthquakes) too deep. They show basis risk.")


# --- Explorer pieces ------------------------------------------------------------------------------
def show_math(col, key: str, text: str) -> None:
    with col.popover("Show the math", icon=":material/calculate:", type="tertiary", key=f"math_{key}"):
        st.markdown(text)


def metric_row(s: dict, n_considered: int, noun: str) -> None:
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Triggering events", s["n"], help=f"In {s['start_year']}–{s['end_year']} (T = {s['T']} years).")
    c1.caption(f"of {n_considered} {noun}")
    c2.metric("Annual rate λ̂", f"{s['rate']:.3f}", help="n / T, with an exact (Garwood) Poisson 95% CI.")
    c2.caption(f"95% CI {s['rate_lo']:.3f}–{s['rate_hi']:.3f}" + (f" · 1 in {1 / s['rate']:.0f} yrs" if s["rate"] else ""))
    c3.metric("P(≥1 trigger / yr)", pct(s["p_ge1"]), help="1 − exp(−λ̂). Empirical: the share of years with a trigger.")
    c3.caption(f"CI {pct(s['p_ge1_lo'])}–{pct(s['p_ge1_hi'])} · empirical {pct(s['empirical_freq'])}")
    c4.metric("Expected loss", pct(s["el_empirical"]),
              help="The average over all T years of each year's total payout, capped at 100%.")
    c4.caption(f"uncapped Σpayout/T: {pct(s['el_poisson'])}")
    c5.metric("Illustrative spread", f"{s['spread'][2]:.0%}–{s['spread'][4]:.0%}",
              help="EL × 2 to EL × 4, a common range of market multiples. Not a price.")
    c5.caption(f"{pct(s['spread'][2])}–{pct(s['spread'][4])} · 2x–4x EL · not a price")
    show_math(c1, "events", explain.triggering_events(s, n_considered, noun))
    show_math(c2, "rate", explain.annual_rate(s) + "\n\n---\n\n" + explain.confidence_interval(s))
    show_math(c3, "p_ge1", explain.p_at_least_one(s))
    show_math(c4, "el", explain.expected_loss(s))
    show_math(c5, "spread", explain.spread(s))


def legend(items: list[tuple[str, str, str]]) -> None:
    """(colour, 'line' or 'dot', label). Colour never appears without its label."""
    shapes = {"line": "width:18px;height:4px;border-radius:2px", "dot": "width:10px;height:10px;border-radius:50%"}
    parts = [f"<span style='display:inline-block;{shapes[shape]};background:{color};vertical-align:middle'></span> "
             f"{label}" for color, shape, label in items]
    st.markdown(f"<div style='font-size:0.85rem;color:{TEXT_SECONDARY}'>{' &nbsp; '.join(parts)}</div>",
                unsafe_allow_html=True)


def cyclone_layers(considered: pd.DataFrame, ev: pd.DataFrame) -> tuple[folium.FeatureGroup, folium.FeatureGroup]:
    lines = track_lines(ds.key, tuple(sorted(considered.storm_id)))
    below, trig = folium.FeatureGroup(name="In box, no trigger"), folium.FeatureGroup(name="Triggered")
    if show_below:
        for r in considered[~considered.storm_id.isin(ev.event_id)].itertuples():
            wind = "unknown" if pd.isna(r.max_wind_in_box) else f"{r.max_wind_in_box:.0f} kt"
            folium.PolyLine(lines[r.storm_id], color=BELOW_COLOR, weight=1.5, opacity=0.7,
                            tooltip=f"{escape(r.name.title())} {r.year} · {wind} in box").add_to(below)
    for r in ev.sort_values("intensity").itertuples():
        color = CAT_COLORS[r.category]
        tip = (f"<b>{escape(r.name.title())} {r.year}</b><br>Cat {r.category} · {r.intensity:.0f} kt in box"
               f" (lifetime peak {r.lifetime_max_wind:.0f})<br>Payout {r.payout:.0%}")
        folium.PolyLine(lines[r.event_id], color=color, weight=3, opacity=0.95,
                        tooltip=folium.Tooltip(tip)).add_to(trig)
        folium.CircleMarker(ll(r.max_wind_lon, r.max_wind_lat), radius=6, color="#ffffff", weight=2, fill=True,
                            fill_color=color, fill_opacity=1,
                            tooltip=folium.Tooltip(tip + "<br><i>strongest point in the box</i>")).add_to(trig)
    return below, trig


def quake_layers(considered: pd.DataFrame, ev: pd.DataFrame) -> tuple[folium.FeatureGroup, folium.FeatureGroup]:
    below, trig = folium.FeatureGroup(name="In box, no trigger"), folium.FeatureGroup(name="Triggered")
    if show_below:
        for r in considered[~considered.id.isin(ev.event_id)].nlargest(1500, "mag").itertuples():
            folium.CircleMarker(ll(r.lon, r.lat), radius=quake_radius(r.mag) * 0.6, color=BELOW_COLOR, weight=1,
                                fill=True, fill_opacity=0.35,
                                tooltip=f"M{r.mag:.1f} · {r.time:%Y-%m-%d} · {r.depth_km:.0f} km").add_to(below)
    for r in ev.sort_values("intensity").itertuples():
        tip = (f"<b>M{r.intensity:.1f} {r.date:%Y-%m-%d}</b><br>{escape(r.name)}<br>"
               f"depth {r.depth_km:.0f} km · payout {r.payout:.0%}")
        folium.CircleMarker(ll(r.lon, r.lat), radius=quake_radius(r.intensity), color="#ffffff", weight=2,
                            fill=True, fill_color=QUAKE_COLOR, fill_opacity=0.9,
                            tooltip=folium.Tooltip(tip)).add_to(trig)
    return below, trig


def near_miss_layer(near: pd.DataFrame) -> folium.FeatureGroup:
    group = folium.FeatureGroup(name="Near misses")
    outside = tuple(sorted(near.loc[near.kind == OUTSIDE, "event_id"])) if is_hu else ()
    lines = track_lines(ds.key, outside) if outside else {}
    for r in near.itertuples():
        tip = folium.Tooltip(f"<b>Near miss: {escape(str(r.name))} {r.year}</b><br>{escape(r.detail)}")
        if r.event_id in lines:
            folium.PolyLine(lines[r.event_id], color=NEAR_COLOR, weight=2, opacity=0.8, dash_array="5 5",
                            tooltip=tip).add_to(group)
        folium.CircleMarker(ll(r.lon, r.lat), radius=6, color="#ffffff", weight=2, fill=True, fill_color=NEAR_COLOR,
                            fill_opacity=1, tooltip=tip).add_to(group)
    return group


def near_miss_section(near: pd.DataFrame) -> None:
    st.markdown("#### Near misses: basis risk")
    st.caption("Events that came close to paying but didn't. A parametric contract pays on the measurement, not on "
               "the damage, so a storm just outside the box or just below the threshold can still do great harm "
               "and pay nothing. That gap is **basis risk**. Moving the box or the threshold trades one near miss "
               "for another.")
    if near.empty:
        st.caption("None in this window.")
        return
    st.dataframe(pd.DataFrame({
        "Event": near["name"].astype(str), "Date (UTC)": near["date"].dt.strftime("%Y-%m-%d"),
        "Why it didn't pay": near["kind"].str.capitalize(), "Detail": near["detail"],
    }), hide_index=True, width="stretch")


def event_table(ev: pd.DataFrame) -> None:
    common = {"Date (UTC)": ev["date"].dt.strftime("%Y-%m-%d %H:%M"), "Payout": ev["payout"] * 100}
    pct_col = st.column_config.NumberColumn(format="%d%%")
    whole = st.column_config.NumberColumn(format="%d")
    if is_hu:
        table = pd.DataFrame({
            "Storm": ev["name"].str.title(), "ID": ev["event_id"], "Date (UTC)": common["Date (UTC)"],
            "Wind in box (kt)": ev["intensity"].round(0), "mph": (ev["intensity"] * config.KT_TO_MPH).round(0),
            "Category": ev["category"], "Lifetime peak (kt)": ev["lifetime_max_wind"].round(0),
            "Payout": common["Payout"], "Landfall in box": ev["landfall_in_box"],
        })
        if ds.key == "hurdat":
            table["NHC report"] = pd.Series([report_url(i, n, y) for i, n, y in
                                             zip(ev.event_id, ev.name, ev.year, strict=True)],
                                            index=ev.index, dtype="string")
        table.insert(0, "Replay", ":material/play_circle: Replay")
        columns = {"Wind in box (kt)": whole, "mph": whole, "Lifetime peak (kt)": whole, "Payout": pct_col,
                   "NHC report": st.column_config.LinkColumn(display_text="report"),
                   "Replay": st.column_config.ButtonColumn("Replay", key="replay_click", type="tertiary",
                                                           help="Step through this storm's track and see when "
                                                                "the trigger was reached.")}
    else:
        table = pd.DataFrame({
            "Place": ev["name"], "Date (UTC)": common["Date (UTC)"], "Magnitude": ev["intensity"],
            "Type": ev["mag_type"], "Depth (km)": ev["depth_km"].round(0), "Payout": common["Payout"],
            "USGS": ev["url"],
        })
        columns = {"Magnitude": st.column_config.NumberColumn(format="M%.1f"), "Depth (km)": whole,
                   "Payout": pct_col, "USGS": st.column_config.LinkColumn(display_text="event page")}
    table = table.sort_values("Date (UTC)", ascending=False).reset_index(drop=True)  # click.row = position here
    st.dataframe(table, hide_index=True, width="stretch", column_config=columns,
                 alt="Events that met the trigger in this window")
    if is_hu and (click := ss.get("replay_click")) is not None:
        row = ev.set_index("event_id").loc[table["ID"].iloc[click.row]]
        replay_dialog(table["ID"].iloc[click.row], row["name"].title(), int(row["year"]), float(row["payout"]))


@st.dialog("Storm replay", width="large", icon=":material/play_circle:")
def replay_dialog(storm_id: str, name: str, year: int, payout: float) -> None:
    poly = current_poly()
    tracks, _ = load_tracks(ds.key)
    s = sample(tracks[tracks.storm_id == storm_id], poly, tropical_only=tropical_only)
    threshold = min(ladder.thresholds)
    ms = moments(s, threshold)
    st.markdown(f"### {name} {year}")
    st.caption(f"The track is shown every 10 minutes, interpolated between the 6-hourly fixes. This contract pays "
               f"{payout:.0%} for this storm, from the strongest wind inside the box.")
    st.markdown("\n".join(f"- **{m.time:%d %b %H:%M} UTC** · {m.label}: {describe(m.wind_kt)}" for m in ms))

    hourly = s[s.time.dt.minute == 0].copy()
    hours = hourly["time"].dt.strftime("%d %b %H:%M").tolist()
    entered = next((m.time for m in ms if m.label == "Entered the box"), None)
    first = 0 if entered is None else int((hourly["time"] < entered - pd.Timedelta(hours=6)).sum())
    when = st.select_slider("Step through the storm", options=hours, value=hours[min(first, len(hours) - 1)],
                            key="replay_step", help="Starts 6 hours before the storm reaches the box.")
    now = hourly.iloc[hours.index(when)]
    reached = next((m for m in ms if m.label.startswith("Reached")), None)
    c1, c2, c3 = st.columns(3)
    c1.metric("Wind", f"{now.wind_kt:.0f} kt" if pd.notna(now.wind_kt) else "unknown",
              help=describe(now.wind_kt))
    c2.metric("Centre in the box", "yes" if now.in_box and now.eligible else "no")
    c3.metric("Trigger", "reached" if reached and now.time >= reached.time else "not yet")

    chart = pd.DataFrame({"time": hourly["time"].dt.strftime("%Y-%m-%dT%H:%M:%SZ"), "wind": hourly["wind_kt"]})
    inside = hourly.in_box & hourly.eligible
    spans = []  # [start, end] of each stretch in the box
    for _, g in hourly[inside].groupby((~inside).cumsum()[inside]):
        spans.append([{"xAxis": g.time.iloc[0].strftime("%Y-%m-%dT%H:%M:%SZ")},
                      {"xAxis": g.time.iloc[-1].strftime("%Y-%m-%dT%H:%M:%SZ")}])
    st.echarts_chart(
        {
            "dataset": {"source": chart},
            "tooltip": {"trigger": "axis", "valueFormatter": "%.0f kt"},
            "grid": {"left": 48, "right": 72, "top": 16, "bottom": 32},
            "xAxis": {"type": "time"},
            "yAxis": {"name": "kt"},
            "series": [{
                "type": "line", "name": "Wind", "showSymbol": False, "encode": {"x": "time", "y": "wind"},
                "itemStyle": {"color": CAT_COLORS[4]},
                "markArea": {"itemStyle": {"color": "rgba(37,125,224,0.12)"}, "data": spans},
                "markLine": {"symbol": "none", "lineStyle": {"color": BOX_COLOR, "type": "dashed"}, "data": [
                    *({"yAxis": th, "name": f"{th:g} kt", "label": {"formatter": f"{th:g} kt"}}
                      for th in ladder.thresholds),
                    {"xAxis": now.time.strftime("%Y-%m-%dT%H:%M:%SZ"), "label": {"show": False},
                     "lineStyle": {"color": NEAR_COLOR, "type": "solid"}},
                ]},
            }],
        },
        height=260, key="replay_chart",
        alt=f"Wind speed of {name} {year} over time; shaded where its centre was in the box",
    )
    st.caption("Shaded: the centre was in the box. Dashed lines: trigger thresholds. Orange: the moment on the "
               "slider. A parametric contract pays from published track data like this, usually within days or "
               "weeks; an indemnity claim waits for losses to be adjusted.")


def payout_timeline(ev_all: pd.DataFrame) -> None:
    yearly = annual_payouts(ev_all, start_year, ds.end).rename("payout").reset_index()
    yearly["year"] = yearly["year"].astype(str)  # category axis: years are labels, not positions
    st.echarts_chart(
        {
            "dataset": {"source": yearly},
            "tooltip": {"trigger": "axis", "valueFormatter": "percent"},
            "grid": {"left": 48, "right": 16, "top": 16, "bottom": 32},
            "xAxis": {"type": "category"},
            "yAxis": {"max": 1, "axisLabel": {"formatter": "percent"}},
            "series": [{"type": "bar", "name": "Payout", "encode": {"x": "year", "y": "payout"},
                        "itemStyle": {"color": CAT_COLORS[3]}, "barMaxWidth": 12}],
        },
        height=240, key="timeline",
        alt=f"Payout by year {start_year}–{ds.end}: {int((yearly.payout > 0).sum())} years with a payout",
    )
    st.caption("Each bar is that year's total payout, capped at 100%: a bond can lose its principal only once. "
               "Expected loss is the average bar height over all years, empty ones included.")


def sensitivity_section(ev_all: pd.DataFrame) -> None:
    years = sorted({*(y for y in ds.sensitivity_years if ds.first <= y < ds.end), start_year})
    sens = sensitivity(ev_all, ds.end, years)
    chart = pd.DataFrame({
        "start": sens["start_year"].astype(str), "ci_low": sens["rate_lo"],
        "ci_width": sens["rate_hi"] - sens["rate_lo"], "rate": sens["rate"], "ci_high": sens["rate_hi"],
    })
    band = {"type": "bar", "stack": "ci", "stackStrategy": "all", "barMaxWidth": 28, "tooltip": {"show": False}}
    st.echarts_chart(
        {
            "dataset": {"source": chart},
            "tooltip": {"trigger": "item", "valueFormatter": "%.3f / yr"},
            "legend": {"data": ["Annual rate λ̂", "95% CI"], "top": 0},
            "grid": {"left": 56, "right": 16, "top": 36, "bottom": 32},
            "xAxis": {"type": "category", "name": "Start year", "nameLocation": "middle", "nameGap": 24},
            "yAxis": {"name": "Triggers / yr"},
            "series": [
                {**band, "name": "ci_base", "encode": {"x": "start", "y": "ci_low"},
                 "itemStyle": {"color": "transparent"}},
                {**band, "name": "95% CI", "encode": {"x": "start", "y": "ci_width"}, "itemStyle": {"color": "#b6d5f8"}},
                {"type": "scatter", "name": "Annual rate λ̂", "symbolSize": 10,
                 "itemStyle": {"color": CAT_COLORS[4], "borderColor": "#ffffff", "borderWidth": 2},
                 "encode": {"x": "start", "y": "rate", "tooltip": ["rate", "ci_low", "ci_high"]}},
            ],
        },
        height=260, key="sensitivity_chart",
        alt="Annual trigger rate and its 95% confidence interval for each start year",
    )
    st.dataframe(pd.DataFrame({
        "Start year": sens["start_year"], "Years": sens["T"], "Events": sens["n"],
        "λ̂ / yr": sens["rate"].map("{:.3f}".format),
        "95% CI": [f"{a:.3f}–{b:.3f}" for a, b in zip(sens.rate_lo, sens.rate_hi, strict=True)],
        "P(≥1/yr)": sens["p_ge1"].map(pct), "EL": sens["el_empirical"].map(pct),
    }), hide_index=True, width="stretch")
    st.caption(ds.caveat)


def lesson_banner() -> None:
    """While a lesson is active, remind the learner what to try and offer the way back."""
    if (lesson := LESSONS_BY_KEY.get(ss.lesson)) is None:
        return
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(f":material/school: **Lesson: {lesson.title}**", width="stretch")
            st.button("Back to lesson", icon=":material/arrow_back:", on_click=go_to_tab, args=("Learn",),
                      key="banner_back")
            st.button("Close", icon=":material/close:", on_click=end_lesson, key="banner_close", type="tertiary")
        st.markdown(f"**Try it.** {lesson.try_it}")


def view_signature(poly) -> str:
    """Everything that changes the answer: a new box or trigger asks for a new guess."""
    return repr((ds.key, poly.wkt, ladder.tiers, start_year, max_depth, tropical_only))


def make_guess(sig: str) -> None:
    ss.guesses = {**ss.guesses, sig: ss.guess_choice}


def guess_panel(sig: str) -> None:
    with st.container(border=True):
        st.markdown(":material/psychology_alt: **Guess first.** Look at the box and the trigger in the sidebar. "
                    "How often do you think this trigger is hit?")
        with st.container(horizontal=True, vertical_alignment="bottom"):
            st.select_slider("Your guess", options=list(GUESSES), value="1 in 10 years", key="guess_choice",
                             width="stretch")
            st.button("Reveal", icon=":material/visibility:", type="primary", on_click=make_guess, args=(sig,))


def guess_result(sig: str, s: dict) -> None:
    if (guess := ss.guesses.get(sig)) is None:
        return
    verdict, text = feedback(guess, s)
    (st.success if verdict == INSIDE else st.warning)(
        text, title="Inside the range" if verdict == INSIDE else f"Your guess was {verdict}",
        icon=":material/check_circle:" if verdict == INSIDE else ":material/info:")


def current_poly():
    """The box being analysed (the dialog reruns on its own, outside render_explorer)."""
    if choice == CUSTOM:
        return shapely.from_wkt(ss.drawn_wkt) if ss.drawn_wkt else None
    return presets[choice].polygon


def challenge_banner(slot, view: View) -> None:
    """The active challenge's checklist, checked against what the Explorer shows now."""
    if (ch := CHALLENGES_BY_KEY.get(ss.challenge)) is None:
        return
    results = ch.check(view)
    done = all(ok for _, ok in results)
    if done and ch.key not in ss.challenges_done:
        ss.challenges_done = ss.challenges_done | {ch.key}
        st.toast(f"Challenge met: {ch.title}", icon=":material/emoji_events:")
    with slot.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(f":material/flag: **Challenge: {ch.title}**", width="stretch")
            st.button("All challenges", icon=":material/arrow_back:", on_click=go_to_tab, args=("Learn",),
                      key="challenge_back")
            st.button("Close", icon=":material/close:", on_click=end_challenge, key="challenge_close",
                      type="tertiary")
        st.markdown(ch.brief)
        icons = {True: ":green[:material/check_circle:]", False: ":gray[:material/radio_button_unchecked:]"}
        st.markdown("\n".join(f"- {icons[ok]} {text}" for text, ok in results))
        if done:
            st.success("Every condition is met. Try another challenge, or see how far you can push this one.",
                       title="Challenge met", icon=":material/emoji_events:")
        elif ch.hint:
            st.caption(f"Hint: {ch.hint}")


def render_explorer() -> None:
    lesson_banner()
    challenge_slot = st.empty()
    if {"hurdat": hurdat, "ibtracs": ibtracs, "quakes": catalog}[ds.key] is None:
        st.error(f"This dataset hasn't been built. Run `python scripts/build_data.py --only {ds.key}`.",
                 title="No data")
        return

    if choice == CUSTOM:
        poly, box_name, note = (shapely.from_wkt(ss.drawn_wkt) if ss.drawn_wkt else None), "Custom box", ""
        if poly is not None and (problem := box_size_problem(poly)):
            st.warning(problem, title="Box too large")
            poly = None  # keep the map and drawing tools, skip the analysis
    else:
        poly, box_name, note = presets[choice].polygon, choice, presets[choice].note

    if poly is None:
        st.subheader("Draw a box to begin")
        st.caption("Use the ▭ or ⬠ tool at the top left of the map.")
    else:
        with st.container(horizontal=True, vertical_alignment="bottom"):
            st.subheader(box_name, width="stretch")
            name_key = f"save_name::{peril}::{box_name}"  # one name field per box
            st.text_input("Save as", value=box_name, key=name_key, width=220, max_chars=60)
            st.button("Save box", icon=":material/bookmark_add:", on_click=save_box,
                      args=(SavedBox(box_name, peril.lower(), poly.wkt, ladder.tiers, max_depth), name_key),
                      help="The Live Quakes tab checks new earthquakes against saved boxes.")
            with st.popover("Share", icon=":material/share:"):
                st.markdown("Every setting on this page, including a drawn box and a payout ladder, is in the page "
                            "address. Copy it from the address bar to share this view.")
        if note:
            st.caption(note)

    center, zoom = ds.view
    layers: list[folium.FeatureGroup] = []
    hidden = False
    if poly is not None:
        center, zoom = view_for(poly)
        if is_hu:
            cx = cached_crossings(poly.wkt, tropical_only, ds.key)
            ev_all = apply_trigger(cx, ladder).merge(
                cx[["storm_id", "lifetime_max_wind", "max_wind_lon", "max_wind_lat"]],
                left_on="event_id", right_on="storm_id", how="left")
            considered = cx[cx.year.between(start_year, ds.end)]
            noun = "storms that crossed the box"
        else:
            hits = cached_quake_hits(poly.wkt, float(max_depth))
            ev_all = apply_quake_trigger(hits, ladder)
            considered = hits[hits.time.dt.year.between(start_year, ds.end)]
            noun = f"M{config.QUAKE_MIN_MAG:g}+ quakes in the box"
        ev = ev_all[ev_all.year.between(start_year, ds.end)]
        s = summarize(ev_all, start_year, ds.end)
        sig = view_signature(poly)
        hidden = guess_first and sig not in ss.guesses
        if hidden:
            guess_panel(sig)
            layers = [add_box(poly, folium.FeatureGroup(name="Box"))]  # the tracks would give the answer away
        else:
            if guess_first:
                guess_result(sig, s)
            metric_row(s, len(considered), noun)
            below, trig = (cyclone_layers if is_hu else quake_layers)(considered, ev)
            layers = [below, add_box(poly, folium.FeatureGroup(name="Box")), trig]
            near = cached_near_misses(poly.wkt, ds.key, tropical_only, None if is_hu else float(max_depth),
                                      min(ladder.thresholds), tuple(sorted(ev_all.event_id)), start_year, ds.end)
            if show_near:
                layers.insert(2, near_miss_layer(near))
            challenge_banner(challenge_slot, View(peril, box_name, poly, ladder.tiers, start_year,
                                                  None if is_hu else float(max_depth), s, len(near)))

    m = folium.Map(location=(24, -75), zoom_start=4, tiles=TILES, control_scale=True)
    Draw(export=False, edit_options={"edit": False},
         draw_options={"polyline": False, "circle": False, "marker": False, "circlemarker": False,
                       "polygon": True, "rectangle": True}).add_to(m)
    out = st_folium(m, key="map", height=560, use_container_width=True, center=center, zoom=zoom,
                    feature_group_to_add=layers, returned_objects=["all_drawings"])
    near_item = [(NEAR_COLOR, "dot", "near miss")] if show_near else []
    if is_hu:
        legend([*((c, "line", f"Cat {k}") for k, c in CAT_COLORS.items()),
                (BELOW_COLOR, "line", "crossed, below trigger"), *near_item,
                (BOX_COLOR, "dot", "strongest point in the box · colour = category of the wind <i>inside</i> the box")])
    else:
        legend([(QUAKE_COLOR, "dot", "triggered (size = magnitude)"),
                (BELOW_COLOR, "dot", "in box, below trigger or too deep"), *near_item])

    # A new drawing switches the box to "Custom" and reruns.
    if drawings := (out or {}).get("all_drawings"):
        new = polygon_from_geojson(drawings[-1])
        if new is None:
            st.warning("That shape has no area. Draw a rectangle or polygon.")
        elif new.wkt != ss.drawn_wkt:
            ss.drawn_wkt = new.wkt
            ss.switch_to_custom = ds.box_key
            st.rerun()

    if poly is None or hidden:
        return
    st.markdown(f"#### Triggering events, {start_year}–{ds.end}")
    if len(ev):
        event_table(ev)
    else:
        st.caption("No event met the trigger in this window.")
    if show_near:
        near_miss_section(near)
    st.markdown("#### Payout by year")
    payout_timeline(ev_all)
    st.markdown("#### Sensitivity to start year")
    sensitivity_section(ev_all)


# --- Live tab -------------------------------------------------------------------------------------
def render_live() -> None:
    with st.container(horizontal=True, vertical_alignment="bottom"):
        level = st.selectbox("Feed", list(FEED_LEVEL_LABELS), index=1, key="feed_level",
                             format_func=FEED_LEVEL_LABELS.get, width=180)
        period = st.segmented_control("Period", qk.FEED_PERIODS, default="week", key="feed_period",
                                      required=True, format_func=str.title)
        st.button("Refresh", icon=":material/refresh:", on_click=live_feed.clear,
                  help="Fetch the feed now rather than waiting for the 5-minute cache to expire.")
    try:
        feed, generated, fetched = live_feed(level, period)
    except Exception as e:  # network, HTTP or JSON error
        st.error(f"Couldn't fetch the USGS feed: {e}", title="Feed unavailable")
        return

    quake_boxes = [b for b in ss.saved_boxes if b.peril == "earthquake"]
    checked = check_live(feed, quake_boxes)
    c1, c2, c3 = st.columns(3)
    c1.metric("Events in feed", len(checked))
    c2.metric("Would trigger a saved box", int((checked.status == STATUS_TRIGGERS).sum()))
    c3.metric("In a saved box, below trigger", int((checked.status == STATUS_BELOW).sum()))
    made = f"generated {generated:%Y-%m-%d %H:%M} UTC" if generated is not None else "generation time unknown"
    st.caption(f"USGS {FEED_LEVEL_LABELS[level]} feed, past {period}: {made}; fetched {fetched:%H:%M:%S} UTC and "
               f"cached for 5 minutes. Checked against {len(quake_boxes)} saved earthquake "
               f"box{'es' if len(quake_boxes) != 1 else ''}.")

    m = folium.Map(location=(25, -170), zoom_start=2, tiles=TILES, control_scale=True, world_copy_jump=True)
    boxes = folium.FeatureGroup(name="Saved boxes")
    for b in quake_boxes:
        add_box(b.polygon, boxes, tooltip=escape(f"{b.name}: {b.describe()}"))
    boxes.add_to(m)
    events = folium.FeatureGroup(name="Events")
    ranked = checked.assign(_o=checked.status.map(STATUS_ORDER))
    for r in ranked.sort_values(["_o", "mag"], ascending=[False, True]).itertuples():  # triggers drawn last, on top
        tip = (f"<b>M{r.mag:.1f}</b> {escape(r.place)}<br>{r.time:%Y-%m-%d %H:%M} UTC · depth {r.depth_km:.0f} km"
               f"<br><b>{r.status}</b>: {escape(r.why)}")
        folium.CircleMarker(ll(r.lon, r.lat), radius=quake_radius(r.mag), color="#ffffff", weight=1, fill=True,
                            fill_color=STATUS_COLORS[r.status], fill_opacity=0.5 if r.status == STATUS_OUTSIDE else 0.9,
                            tooltip=folium.Tooltip(tip)).add_to(events)
    events.add_to(m)
    st_folium(m, key="live_map", height=480, use_container_width=True, returned_objects=[])
    legend([(STATUS_COLORS[s], "dot", s) for s in (STATUS_TRIGGERS, STATUS_BELOW, STATUS_OUTSIDE)]
           + [(BOX_COLOR, "line", "saved box")])

    st.markdown("#### Events")
    show = ranked.sort_values(["_o", "time"], ascending=[True, False])
    st.dataframe(pd.DataFrame({
        "Status": show["status"], "Why": show["why"], "Saved boxes": show["boxes"], "Payout": show["payout"] * 100,
        "Magnitude": show["mag"], "Place": show["place"], "Time (UTC)": show["time"].dt.strftime("%Y-%m-%d %H:%M"),
        "Depth (km)": show["depth_km"].round(0), "USGS": show["url"],
    }), hide_index=True, width="stretch", column_config={
        "Payout": st.column_config.NumberColumn(format="%d%%"),
        "Magnitude": st.column_config.NumberColumn(format="M%.1f"),
        "Depth (km)": st.column_config.NumberColumn(format="%d"),
        "USGS": st.column_config.LinkColumn(display_text="event page"),
    })

    st.markdown("#### Saved boxes")
    st.caption("Save a box in the Trigger Explorer to add it here. Hurricane boxes are kept but not checked against "
               "this feed. Saved boxes last until you close the tab.")
    if not ss.saved_boxes:
        st.info("No saved boxes.")
        if st.button("Restore example boxes", icon=":material/restart_alt:"):
            ss.saved_boxes = default_saved_boxes()
            st.rerun()
        return
    st.dataframe(pd.DataFrame({
        "Name": [b.name for b in ss.saved_boxes],
        "Peril": [b.peril.title() for b in ss.saved_boxes],
        "Trigger": [b.describe() for b in ss.saved_boxes],
        "Bounds (lon, lat)": [", ".join(f"{v:.1f}" for v in b.polygon.bounds) for b in ss.saved_boxes],
    }), hide_index=True, width="stretch")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        remove = st.multiselect("Remove", [b.name for b in ss.saved_boxes], key="remove_boxes", width=360)
        if st.button("Remove selected", icon=":material/delete:", disabled=not remove):
            ss.saved_boxes = [b for b in ss.saved_boxes if b.name not in remove]
            st.rerun()
        if st.button("Reset to examples", icon=":material/restart_alt:"):
            ss.saved_boxes = default_saved_boxes()
            st.rerun()


# --- Learn tab ------------------------------------------------------------------------------------
def go_to_tab(label: str) -> None:
    ss.tab = label


def end_lesson() -> None:
    ss.lesson = None


def end_challenge() -> None:
    ss.challenge = None


def open_challenge(key: str) -> None:
    for widget_key, value in CHALLENGES_BY_KEY[key].settings.items():
        ss[widget_key] = value
    ss.challenge, ss.lesson = key, None
    ss.tab = "Trigger Explorer"


def open_lesson(key: str) -> None:
    """Button callback: set the Explorer's widgets to the lesson's settings, then switch to the Explorer.
    Callbacks run before any widget is created, so their keys can still be assigned."""
    for widget_key, value in LESSONS_BY_KEY[key].settings.items():
        ss[widget_key] = value
    ss.lesson, ss.challenge = key, None
    ss.lessons_opened = ss.lessons_opened | {key}
    ss.tab = "Trigger Explorer"


def render_learn() -> None:
    st.markdown("### Learn how parametric triggers work")
    st.markdown("Each lesson takes a few minutes. **Open in the Explorer** sets up the map and controls for "
                "that lesson, so you can see the idea in real historical data and then change it yourself. "
                "In the Explorer, **Show the math** under any number shows how it was calculated.")
    opened = len(ss.lessons_opened & LESSONS_BY_KEY.keys())
    st.progress(opened / len(LESSONS), text=f"{opened} of {len(LESSONS)} lessons opened in the Explorer")
    for i, lesson in enumerate(LESSONS, start=1):
        done = " :material/check_circle:" if lesson.key in ss.lessons_opened else ""
        with st.expander(f"{i}. {lesson.title}{done}", icon=f":material/{lesson.icon}:",
                         expanded=lesson.key == ss.lesson):
            st.caption(lesson.summary)
            st.markdown(lesson.body)
            with st.container(border=True):
                st.markdown(f"**Try it.** {lesson.try_it}")
                st.button("Open in the Explorer", icon=":material/map:", type="primary",
                          key=f"open_{lesson.key}", on_click=open_lesson, args=(lesson.key,))
            st.markdown(f"**Check yourself.** {lesson.question}")
            with st.popover("Show answer", icon=":material/lightbulb:", key=f"answer_{lesson.key}"):
                st.markdown(lesson.answer)

    st.markdown("### Design challenges")
    done = len(ss.challenges_done & CHALLENGES_BY_KEY.keys())
    st.markdown(f"Put the lessons to work: each challenge sets a goal for a real contract, and the Explorer checks "
                f"your design as you change it. **{done} of {len(CHALLENGES)} met.**")
    for ch in CHALLENGES:
        with st.container(border=True):
            mark = " :green[:material/emoji_events:]" if ch.key in ss.challenges_done else ""
            st.markdown(f"**{ch.title}**{mark}")
            st.markdown(ch.brief)
            with st.container(horizontal=True):
                st.button("Start challenge", icon=":material/flag:", key=f"start_{ch.key}", on_click=open_challenge,
                          args=(ch.key,))
                with st.popover("Show a solution", icon=":material/key:", key=f"solution_{ch.key}"):
                    st.markdown(ch.solution)

    st.markdown("### Glossary")
    query = st.text_input("Search the glossary", key="glossary_query", placeholder="e.g. basis risk",
                          live=True).strip().lower()
    terms = {k: v for k, v in GLOSSARY.items() if query in k.lower() or query in v.lower()}
    if terms:
        st.table(pd.DataFrame({"Term": list(terms), "Meaning": list(terms.values())}).set_index("Term"),
                 alt="Glossary of terms used in the app")
    else:
        st.caption("No term matches that search.")


# --- Tabs: only the open tab runs (the Live tab makes a network call) ------------------------------
tab_explore, tab_learn, tab_live, tab_method = st.tabs(["Trigger Explorer", "Learn", "Live Quakes", "Methodology"],
                                                       on_change="rerun", key="tab")
if tab_explore.open:
    with tab_explore:
        render_explorer()
if tab_learn.open:
    with tab_learn:
        render_learn()
if tab_live.open:
    with tab_live:
        render_live()
if tab_method.open:
    with tab_method:
        st.markdown((Path(__file__).parent / "METHODOLOGY.md").read_text(encoding="utf-8"))
