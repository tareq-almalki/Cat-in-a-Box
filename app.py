"""Cat-in-a-Box: Parametric Trigger Explorer — Streamlit entry point.

Coordinate convention: everything in src/ is (lon, lat). This file is the only
place that converts to folium's (lat, lon) — see `ll()` and `ring_ll()`.
"""
from __future__ import annotations

import math
from html import escape
from pathlib import Path

import folium
import numpy as np
import pandas as pd
import shapely
import streamlit as st
from folium.plugins import Draw
from streamlit_folium import st_folium

from src import config
from src import quakes as qk
from src.geometry import (
    box_size_problem, crossings, polygon_from_geojson, polygon_from_param, polygon_to_param, quake_crossings,
)
from src.live import (
    STATUS_BELOW, STATUS_ORDER, STATUS_OUTSIDE, STATUS_TRIGGERS, SavedBox, check_live, default_saved_boxes,
)
from src.presets import presets_for
from src.stats import annual_payouts, sensitivity, summarize
from src.triggers import Ladder, apply_quake_trigger, apply_trigger, category_ladder

st.set_page_config(page_title="Cat-in-a-Box: parametric trigger explorer", layout="wide")

CUSTOM = "Custom — draw on map"
HURRICANE, EARTHQUAKE = "Hurricane", "Earthquake"
DATASETS = {"Atlantic (HURDAT2)": "hurdat", "Global (IBTrACS)": "ibtracs"}
# Ordinal one-hue ramp (validated: monotone lightness, light end ≥ 2:1 on white).
CAT_COLORS = {1: "#84b9f3", 2: "#519ced", 3: "#257de0", 4: "#1b64be", 5: "#0e3d7e"}
QUAKE_COLOR = "#1b64be"
BELOW_COLOR = "#a8a8a8"   # in/through the box but did not trigger
BOX_COLOR = "#191919"
TEXT_SECONDARY = "#666666"
# Status colors are reserved for live state and always shown with a text label.
STATUS_COLORS = {STATUS_TRIGGERS: "#dc3c3d", STATUS_BELOW: "#fbb315", STATUS_OUTSIDE: "#a8a8a8"}
TILES = "Esri.WorldGrayCanvas"
FEED_LEVEL_LABELS = {"significant": "Significant", "4.5": "M4.5+", "2.5": "M2.5+", "1.0": "M1.0+", "all": "All"}

pct = "{:.1%}".format


# ---------------------------------------------------------------------------
# (lon, lat) → (lat, lon): the one conversion boundary
# ---------------------------------------------------------------------------
def ll(lon: float, lat: float) -> tuple[float, float]:
    return (lat, lon)


def ring_ll(coords) -> list[tuple[float, float]]:
    return [ll(x, y) for x, y in coords]


def polygon_rings_ll(poly) -> list[list[tuple[float, float]]]:
    parts = poly.geoms if hasattr(poly, "geoms") else [poly]
    return [ring_ll(p.exterior.coords) for p in parts]


def view_for(poly) -> tuple[tuple[float, float], int]:
    minx, miny, maxx, maxy = poly.bounds
    extent = max(maxx - minx, (maxy - miny) * 1.3, 0.05)
    zoom = int(np.clip(round(math.log2(360 / extent)) - 1, 3, 10))
    return ll((minx + maxx) / 2, (miny + maxy) / 2), zoom


def quake_radius(mag: float) -> float:
    return float(np.clip(3 + (mag - 5) * 3, 3, 16))


def box_layer(poly, name: str = "Box", tooltip: str | None = None, group: folium.FeatureGroup | None = None):
    fg = group or folium.FeatureGroup(name=name)
    for ring in polygon_rings_ll(poly):
        folium.Polygon(ring, color=BOX_COLOR, weight=2, dash_array="6 4", fill=True, fill_opacity=0.04,
                       tooltip=tooltip).add_to(fg)
    return fg


# ---------------------------------------------------------------------------
# Data (cached)
# ---------------------------------------------------------------------------
TRACK_FILES = {
    "hurdat": (config.HURDAT_ATL_PARQUET, config.HURDAT_ATL_STORMS_PARQUET),
    "ibtracs": (config.IBTRACS_PARQUET, config.IBTRACS_STORMS_PARQUET),
}


@st.cache_data(show_spinner="Loading cyclone tracks…")
def load_tracks(dataset: str) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    tracks_path, storms_path = TRACK_FILES[dataset]
    if not tracks_path.exists():
        return None
    return pd.read_parquet(tracks_path), pd.read_parquet(storms_path)


@st.cache_data(show_spinner="Loading the earthquake catalog…")
def load_quakes() -> pd.DataFrame | None:
    if not config.QUAKES_PARQUET.exists():
        return None
    return pd.read_parquet(config.QUAKES_PARQUET)


@st.cache_data(show_spinner="Finding storms that crossed the box…", max_entries=64)
def cached_crossings(poly_wkt: str, tropical_only: bool, dataset: str) -> pd.DataFrame:
    tracks, storms = load_tracks(dataset)
    return crossings(tracks, shapely.from_wkt(poly_wkt), tropical_only=tropical_only, storms=storms)


@st.cache_data(show_spinner="Finding earthquakes in the box…", max_entries=64)
def cached_quake_hits(poly_wkt: str, max_depth_km: float | None) -> pd.DataFrame:
    return quake_crossings(load_quakes(), shapely.from_wkt(poly_wkt), max_depth_km=max_depth_km)


@st.cache_data(max_entries=4)
def track_lines(dataset: str, storm_ids: tuple[str, ...]) -> dict[str, list[tuple[float, float]]]:
    tracks, _ = load_tracks(dataset)
    sub = tracks[tracks.storm_id.isin(storm_ids)]
    return {sid: list(zip(g.lon, g.lat)) for sid, g in sub.groupby("storm_id")}


@st.cache_data(ttl="5m", show_spinner="Fetching the USGS feed…", max_entries=20)
def live_feed(level: str, period: str) -> tuple[pd.DataFrame, pd.Timestamp | None, pd.Timestamp]:
    feed, generated = qk.fetch_feed(level, period)
    return feed, generated, pd.Timestamp.now(tz="UTC")


def report_url(storm_id: str, name: str, year: int) -> str | None:
    """NHC Tropical Cyclone Report PDF; reliably available from 1995."""
    if year < 1995 or not name or name.upper().startswith("UNNAMED"):
        return None
    return f"https://www.nhc.noaa.gov/data/tcr/{storm_id}_{name.title()}.pdf"


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
ss = st.session_state
ss.setdefault("drawn_wkt", None)
if "saved_boxes" not in ss:
    ss.saved_boxes = default_saved_boxes()
if pending := ss.pop("switch_to_custom", None):
    ss[pending] = CUSTOM  # the box selectbox's key; must be set before the selectbox is created
if ss.drawn_wkt is None and (shared := st.query_params.get("poly")):
    restored = polygon_from_param(shared)  # a shared link with a custom box
    ss.drawn_wkt = restored.wkt if restored is not None else None


def parse_ladder_param(text: str | None, first: str) -> pd.DataFrame | None:
    """'3:25,4:50,5:100' → editor rows; None if absent or malformed."""
    try:
        pairs = [x.split(":") for x in text.split(",")] if text and len(text) < 200 else None
        if pairs and len(pairs) > config.MAX_LADDER_TIERS:
            return None
        return pd.DataFrame({first: [float(a) for a, _ in pairs], "Payout %": [float(b) for _, b in pairs]}) if pairs else None
    except ValueError:
        return None


def ladder_param(ladder: Ladder) -> str:
    return ",".join(f"{t:g}:{p * 100:g}" for t, p in ladder.tiers)


hurdat = load_tracks("hurdat")
ibt = load_tracks("ibtracs")
HU_END = int(hurdat[0].year.max())
HU_FIRST = int(hurdat[0].year.min())
# IBTrACS and the quake catalog run to the build date: only complete years count.
IB_END = int(ibt[0].datetime.max().year) - 1 if ibt is not None else 2025
IB_FIRST = config.IBTRACS_FIRST_YEAR
catalog = load_quakes()
# The quake catalog runs to the build date; only complete years enter the statistics.
EQ_END = int(catalog.time.max().year) - 1 if catalog is not None else 2025
EQ_FIRST = int(config.QUAKE_CATALOG_START[:4])


def save_box(box: SavedBox, name_key: str) -> None:
    name = (ss.get(name_key) or box.name).strip()[:60]
    others = [b for b in ss.saved_boxes if b.name != name]
    if len(others) >= config.MAX_SAVED_BOXES:
        st.toast(f"You can keep up to {config.MAX_SAVED_BOXES} boxes. Remove one in the Live Quakes tab first.",
                 icon=":material/block:")
        return
    ss.saved_boxes = [*others, SavedBox(name, box.peril, box.wkt, box.tiers, box.max_depth_km)]
    st.toast(f"Saved “{name}”. The Live tab checks new quakes against it.", icon=":material/bookmark_added:")


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("Trigger")
    peril = st.segmented_control("Peril", [HURRICANE, EARTHQUAKE], default=HURRICANE, key="peril", required=True,
                                 bind="query-params")
    is_hu = peril == HURRICANE
    dataset = "quakes"
    if is_hu:
        ds_label = st.segmented_control("Track data", list(DATASETS), default="Atlantic (HURDAT2)", key="hu_data",
                                        required=True, bind="query-params",
                                        help="NOAA HURDAT2 for the North Atlantic; IBTrACS (USA-agency 1-minute "
                                             "winds) for every other basin.")
        dataset = DATASETS[ds_label]
    box_key = {"hurdat": "box_Hurricane", "ibtracs": "box_Hurricane_global", "quakes": "box_Earthquake"}[dataset]

    presets = {p.name: p for p in (presets_for("hurricane", dataset) if is_hu else presets_for("earthquake"))}
    choice = st.selectbox("Box", [*presets, CUSTOM], key=box_key, bind="query-params",
                          help="Pick a preset, or draw a rectangle/polygon on the map.")
    if choice == CUSTOM and ss.drawn_wkt:
        st.query_params["poly"] = polygon_to_param(shapely.from_wkt(ss.drawn_wkt))
    else:
        st.query_params.pop("poly", None)

    mode = st.segmented_control("Payout", ["Simple (100%)", "Ladder"], default="Simple (100%)",
                                key=f"mode_{peril}", required=True, bind="query-params")
    max_depth = None
    if is_hu:
        if mode == "Simple (100%)":
            min_cat = st.select_slider("Minimum Saffir-Simpson category", options=[1, 2, 3, 4, 5], value=3,
                                       key="min_cat", bind="query-params")
            ladder = category_ladder({min_cat: 1.0})
            kt = config.SAFFIR_SIMPSON_KT[min_cat]
            st.caption(f"Pays 100% if max wind in the box ≥ {kt} kt ({kt * config.KT_TO_MPH:.0f} mph).")
        else:
            if "lad_hu_init" not in ss:  # from a shared link, once; the editor then owns its state
                ss.lad_hu_init = parse_ladder_param(st.query_params.get("lad_hu"), "Category")
            tiers = st.data_editor(
                ss.lad_hu_init if ss.lad_hu_init is not None else
                pd.DataFrame({"Category": [3, 4, 5], "Payout %": [25.0, 50.0, 100.0]}),
                num_rows="dynamic", hide_index=True, key="ladder_hu",
                column_config={
                    "Category": st.column_config.NumberColumn(min_value=1, max_value=5, step=1, required=True),
                    "Payout %": st.column_config.NumberColumn(min_value=1, max_value=100, step=1, required=True),
                },
            ).dropna()
            try:
                if len(set(tiers["Category"])) != len(tiers):
                    raise ValueError("each category can appear only once")
                ladder = category_ladder({int(c): float(p) / 100 for c, p in zip(tiers["Category"], tiers["Payout %"])})
            except (ValueError, KeyError) as e:
                st.error(f"Ladder: {e}")
                st.stop()
            st.query_params["lad_hu"] = ",".join(f"{int(c)}:{p:g}" for c, p in zip(tiers["Category"], tiers["Payout %"]))
            st.caption("Payout = the highest tier met.")
    else:
        if mode == "Simple (100%)":
            min_mag = st.slider("Minimum magnitude", 5.0, 9.5, config.QUAKE_DEFAULT_MIN_MAG, 0.1, key="min_mag",
                                format="M%.1f", bind="query-params")
            ladder = Ladder([(min_mag, 1.0)])
            st.caption(f"Pays 100% for an earthquake of M{min_mag:.1f} or larger.")
        else:
            if "lad_eq_init" not in ss:
                ss.lad_eq_init = parse_ladder_param(st.query_params.get("lad_eq"), "Magnitude")
            tiers = st.data_editor(
                ss.lad_eq_init if ss.lad_eq_init is not None else
                pd.DataFrame({"Magnitude": [7.0, 7.5, 8.0], "Payout %": [25.0, 50.0, 100.0]}),
                num_rows="dynamic", hide_index=True, key="ladder_eq",
                column_config={
                    "Magnitude": st.column_config.NumberColumn(min_value=5.0, max_value=9.5, step=0.1,
                                                               format="%.1f", required=True),
                    "Payout %": st.column_config.NumberColumn(min_value=1, max_value=100, step=1, required=True),
                },
            ).dropna()
            try:
                ladder = Ladder([(float(m), float(p) / 100) for m, p in zip(tiers["Magnitude"], tiers["Payout %"])])
            except (ValueError, KeyError) as e:
                st.error(f"Ladder: {e}")
                st.stop()
            st.query_params["lad_eq"] = ladder_param(ladder)
            st.caption("Payout = the highest tier met.")
        max_depth = st.slider("Maximum depth (km)", 10, 700, config.QUAKE_DEFAULT_MAX_DEPTH_KM, 10, key="max_depth",
                              bind="query-params", help="Deep earthquakes shake the surface far less. 700 km ≈ no limit.")

    first, end, default_start, start_key, start_help = {
        "hurdat": (HU_FIRST, HU_END, config.DEFAULT_START_YEAR, "start_Hurricane",
                   "1966 ≈ start of routine satellite coverage."),
        "ibtracs": (IB_FIRST, IB_END, config.IBTRACS_DEFAULT_START_YEAR, "start_Hurricane_global",
                    "USA-agency winds are sparse before the satellite era, especially in the Southern Hemisphere."),
        "quakes": (EQ_FIRST, EQ_END, config.QUAKE_DEFAULT_START_YEAR, "start_Earthquake",
                   "The M5+ catalog is reasonably complete for M7+ from 1900, M6+ from the 1960s."),
    }[dataset]
    start_year = st.slider("Start year", first, end - 1, default_start, key=start_key, bind="query-params",
                           help=f"Window runs to {end}, the latest complete year in the data. {start_help}")
    tropical_only = True
    if is_hu:
        tropical_only = st.toggle("Tropical phases only", value=True, key="tropical_only",
                                  bind="query-params", help="Ignore extratropical/remnant-low portions of tracks (EX, LO, WV, DB).")
    show_below = st.toggle("Show events in the box that didn't trigger", value=True, key="show_below",
                           bind="query-params")


# ---------------------------------------------------------------------------
# Tab bodies
# ---------------------------------------------------------------------------
def metric_row(s: dict, n_considered: int, noun: str) -> None:
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Triggering events", s["n"], help=f"In {s['start_year']}–{s['end_year']} (T = {s['T']} years).")
    c1.caption(f"of {n_considered} {noun}")
    c2.metric("Annual rate λ̂", f"{s['rate']:.3f}", help="n / T, with an exact (Garwood) Poisson 95% CI.")
    c2.caption(f"95% CI {s['rate_lo']:.3f}–{s['rate_hi']:.3f}" + (f" · 1 in {1 / s['rate']:.0f} yrs" if s["rate"] else ""))
    c3.metric("P(≥1 trigger / yr)", pct(s["p_ge1"]), help="1 − exp(−λ̂). Empirical = share of years with a trigger.")
    c3.caption(f"CI {pct(s['p_ge1_lo'])}–{pct(s['p_ge1_hi'])} · empirical {pct(s['empirical_freq'])}")
    c4.metric("Expected loss", pct(s["el_empirical"]),
              help="Mean over all T years of that year's total payout, capped at 100%.")
    c4.caption(f"uncapped Σpayout/T: {pct(s['el_poisson'])}")
    c5.metric("Illustrative spread", f"{s['spread'][2]:.0%}–{s['spread'][4]:.0%}",
              help="EL × 2 to EL × 4, a typical range of market multiples. An illustration, not a price.")
    c5.caption(f"{pct(s['spread'][2])}–{pct(s['spread'][4])} · 2x–4x EL · not a price")


def legend(items: list[tuple[str, str, str]]) -> None:
    """items: (color, shape 'line'|'dot', label). Colour always comes with a text label."""
    parts = []
    for color, shape, label in items:
        style = ("width:18px;height:4px;border-radius:2px" if shape == "line"
                 else "width:10px;height:10px;border-radius:50%")
        parts.append(f"<span style='display:inline-block;{style};background:{color};vertical-align:middle'></span> {label}")
    st.markdown(f"<div style='font-size:0.85rem;color:{TEXT_SECONDARY}'>{' &nbsp; '.join(parts)}</div>",
                unsafe_allow_html=True)


def render_explorer() -> None:
    missing = {"quakes": catalog is None, "ibtracs": ibt is None, "hurdat": False}[dataset]
    if missing:
        st.error(f"This dataset hasn't been built yet. Run `python scripts/build_data.py --only {dataset}`.",
                 title="No data")
        return

    poly = presets[choice].polygon if choice != CUSTOM else (
        shapely.from_wkt(ss.drawn_wkt) if ss.drawn_wkt else None)
    box_name = choice if choice != CUSTOM else "Custom box"
    note = presets[choice].note if choice != CUSTOM else ""
    if choice == CUSTOM and poly is not None and (problem := box_size_problem(poly)):
        st.warning(problem, title="Box too large")
        poly = None  # keep the map and drawing tools, skip the analysis

    if poly is None:
        st.subheader("Draw a box to begin")
        st.caption("Use the ▭ or ⬠ tool at the top-left of the map.")
    else:
        with st.container(horizontal=True, vertical_alignment="bottom"):
            st.subheader(box_name, width="stretch")
            name_key = f"save_name::{peril}::{box_name}"  # one name field per box
            st.text_input("Save as", value=box_name, key=name_key, width=220, max_chars=60)
            st.button("Save box", icon=":material/bookmark_add:", on_click=save_box,
                      args=(SavedBox(box_name, peril.lower(), poly.wkt, ladder.tiers, max_depth), name_key),
                      help="Saved boxes are checked against live earthquakes in the Live Quakes tab.")
            with st.popover("Share", icon=":material/share:"):
                st.markdown("The page address holds every setting on this page, including a drawn box and a "
                            "payout ladder. Copy it from your browser's address bar to share this view.")
        if note:
            st.caption(note)

    # --- results -----------------------------------------------------------------
    layers: list[folium.FeatureGroup] = []
    center, zoom = {"hurdat": ((24, -75), 4), "ibtracs": ((15, 140), 3), "quakes": ((25, 140), 3)}[dataset]
    ev_all = ev = None
    if poly is not None:
        center, zoom = view_for(poly)
        if is_hu:
            cx = cached_crossings(poly.wkt, tropical_only, dataset)
            ev_all = apply_trigger(cx, ladder).merge(
                cx[["storm_id", "lifetime_max_wind", "max_wind_lon", "max_wind_lat"]],
                left_on="event_id", right_on="storm_id", how="left",
            )
            considered = cx[cx.year.between(start_year, end)]
            noun = "storms that crossed the box"
        else:
            hits = cached_quake_hits(poly.wkt, float(max_depth))
            ev_all = apply_quake_trigger(hits, ladder)
            considered = hits[hits.time.dt.year.between(start_year, end)]
            noun = f"M{config.QUAKE_MIN_MAG:g}+ quakes in the box"
        ev = ev_all[ev_all.year.between(start_year, end)]
        metric_row(summarize(ev_all, start_year, end), len(considered), noun)

        trig_ids = set(ev.event_id)
        fg_below = folium.FeatureGroup(name="In box, no trigger")
        fg_trig = folium.FeatureGroup(name="Triggered")
        if is_hu:
            lines = track_lines(dataset, tuple(sorted(considered.storm_id)))
            if show_below:
                for r in considered[~considered.storm_id.isin(trig_ids)].itertuples():
                    wind = "unknown" if pd.isna(r.max_wind_in_box) else f"{r.max_wind_in_box:.0f} kt"
                    folium.PolyLine(ring_ll(lines[r.storm_id]), color=BELOW_COLOR, weight=1.5, opacity=0.7,
                                    tooltip=f"{escape(r.name.title())} {r.year} · {wind} in box").add_to(fg_below)
            for r in ev.sort_values("intensity").itertuples():
                col = CAT_COLORS[r.category]
                tip = (f"<b>{escape(r.name.title())} {r.year}</b><br>Cat {r.category} · {r.intensity:.0f} kt in box"
                       f" (lifetime peak {r.lifetime_max_wind:.0f})<br>Payout {r.payout:.0%}")
                folium.PolyLine(ring_ll(lines[r.event_id]), color=col, weight=3, opacity=0.95,
                                tooltip=folium.Tooltip(tip)).add_to(fg_trig)
                folium.CircleMarker(ll(r.max_wind_lon, r.max_wind_lat), radius=6, color="#ffffff", weight=2,
                                    fill=True, fill_color=col, fill_opacity=1,
                                    tooltip=folium.Tooltip(tip + "<br><i>max wind in box here</i>")).add_to(fg_trig)
        else:
            if show_below:
                below = considered[~considered.id.isin(trig_ids)].nlargest(1500, "mag")
                for r in below.itertuples():
                    folium.CircleMarker(ll(r.lon, r.lat), radius=quake_radius(r.mag) * 0.6, color=BELOW_COLOR,
                                        weight=1, fill=True, fill_opacity=0.35,
                                        tooltip=f"M{r.mag:.1f} · {r.time:%Y-%m-%d} · {r.depth_km:.0f} km").add_to(fg_below)
            for r in ev.sort_values("intensity").itertuples():
                tip = (f"<b>M{r.intensity:.1f} {r.date:%Y-%m-%d}</b><br>{escape(r.name)}<br>"
                       f"depth {r.depth_km:.0f} km · payout {r.payout:.0%}")
                folium.CircleMarker(ll(r.lon, r.lat), radius=quake_radius(r.intensity), color="#ffffff", weight=2,
                                    fill=True, fill_color=QUAKE_COLOR, fill_opacity=0.9,
                                    tooltip=folium.Tooltip(tip)).add_to(fg_trig)
        layers = [fg_below, box_layer(poly), fg_trig]

    # --- map -----------------------------------------------------------------------------
    m = folium.Map(location=(24, -75), zoom_start=4, tiles=TILES, control_scale=True)
    Draw(export=False,
         draw_options={"polyline": False, "circle": False, "marker": False, "circlemarker": False,
                       "polygon": True, "rectangle": True},
         edit_options={"edit": False}).add_to(m)
    out = st_folium(m, key="map", height=560, use_container_width=True, center=center, zoom=zoom,
                    feature_group_to_add=layers, returned_objects=["all_drawings"])
    if is_hu:
        legend([*((c, "line", f"Cat {k}") for k, c in CAT_COLORS.items()),
                (BELOW_COLOR, "line", "crossed, below trigger"),
                ("#191919", "dot", "max wind in box · colour = category of the wind <i>inside</i> the box")])
    else:
        legend([(QUAKE_COLOR, "dot", "triggered (size = magnitude)"),
                (BELOW_COLOR, "dot", "in box, below trigger or too deep")])

    # A new drawing switches the box to "Custom" and reruns.
    drawings = (out or {}).get("all_drawings") or []
    if drawings:
        new = polygon_from_geojson(drawings[-1])
        if new is None:
            st.warning("That shape has no area — draw a rectangle or polygon.")
        elif new.wkt != ss.drawn_wkt:
            ss.drawn_wkt = new.wkt
            ss.switch_to_custom = box_key
            st.rerun()

    if poly is None:
        return

    # --- event table -------------------------------------------------------------------
    st.markdown(f"#### Triggering events, {start_year}–{end}")
    if len(ev) == 0:
        st.caption("No event met the trigger in this window.")
    elif is_hu:
        table = pd.DataFrame({
            "Storm": ev["name"].str.title(),
            "ID": ev["event_id"],
            "Date (UTC)": ev["date"].dt.strftime("%Y-%m-%d %H:%M"),
            "Wind in box (kt)": ev["intensity"].round(0),
            "mph": (ev["intensity"] * config.KT_TO_MPH).round(0),
            "Category": ev["category"],
            "Lifetime peak (kt)": ev["lifetime_max_wind"].round(0),
            "Payout": ev["payout"] * 100,
            "Landfall in box": ev["landfall_in_box"],
            "NHC report": pd.Series([report_url(i, n, y) if dataset == "hurdat" else None
                                     for i, n, y in zip(ev.event_id, ev.name, ev.year)],
                                    index=ev.index, dtype="string"),
        }).sort_values("Date (UTC)", ascending=False)
        if dataset != "hurdat":
            table = table.drop(columns="NHC report")
        st.dataframe(table, hide_index=True, width="stretch", column_config={
            "Wind in box (kt)": st.column_config.NumberColumn(format="%d"),
            "mph": st.column_config.NumberColumn(format="%d"),
            "Lifetime peak (kt)": st.column_config.NumberColumn(format="%d"),
            "Payout": st.column_config.NumberColumn(format="%d%%"),
            "NHC report": st.column_config.LinkColumn(display_text="report"),
        })
    else:
        table = pd.DataFrame({
            "Place": ev["name"],
            "Date (UTC)": ev["date"].dt.strftime("%Y-%m-%d %H:%M"),
            "Magnitude": ev["intensity"],
            "Type": ev["mag_type"],
            "Depth (km)": ev["depth_km"].round(0),
            "Payout": ev["payout"] * 100,
            "USGS": ev["url"],
        }).sort_values("Date (UTC)", ascending=False)
        st.dataframe(table, hide_index=True, width="stretch", column_config={
            "Magnitude": st.column_config.NumberColumn(format="M%.1f"),
            "Depth (km)": st.column_config.NumberColumn(format="%d"),
            "Payout": st.column_config.NumberColumn(format="%d%%"),
            "USGS": st.column_config.LinkColumn(display_text="event page"),
        })

    # --- timeline -------------------------------------------------------------------------
    st.markdown("#### Payout by year")
    yearly = annual_payouts(ev_all, start_year, end).rename("payout").reset_index()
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
        alt=f"Payout by year {start_year}–{end}: {int((yearly.payout > 0).sum())} years with a payout",
    )
    st.caption("Each bar is that year's total payout, capped at 100% (a bond can only lose its principal once). "
               "Expected loss is the average height across all years, including the empty ones.")

    # --- sensitivity ------------------------------------------------------------------------
    st.markdown("#### Sensitivity to start year")
    base_years = {"hurdat": config.SENSITIVITY_START_YEARS, "ibtracs": config.IBTRACS_SENSITIVITY_START_YEARS,
                  "quakes": config.QUAKE_SENSITIVITY_START_YEARS}[dataset]
    sens = sensitivity(ev_all, end, sorted({*(y for y in base_years if first <= y < end), start_year}))
    chart = pd.DataFrame({
        "start": sens["start_year"].astype(str),
        "ci_low": sens["rate_lo"],
        "ci_width": sens["rate_hi"] - sens["rate_lo"],
        "rate": sens["rate"],
        "ci_high": sens["rate_hi"],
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
                {**band, "name": "95% CI", "encode": {"x": "start", "y": "ci_width"},
                 "itemStyle": {"color": "#b6d5f8"}},
                {"type": "scatter", "name": "Annual rate λ̂", "symbolSize": 10,
                 "itemStyle": {"color": CAT_COLORS[4], "borderColor": "#ffffff", "borderWidth": 2},
                 "encode": {"x": "start", "y": "rate", "tooltip": ["rate", "ci_low", "ci_high"]}},
            ],
        },
        height=260, key="sensitivity_chart",
        alt="Annual trigger rate with its 95% confidence interval for each start year",
    )
    st.dataframe(pd.DataFrame({
        "Start year": sens["start_year"],
        "Years": sens["T"],
        "Events": sens["n"],
        "λ̂ / yr": sens["rate"].map("{:.3f}".format),
        "95% CI": [f"{a:.3f}–{b:.3f}" for a, b in zip(sens.rate_lo, sens.rate_hi)],
        "P(≥1/yr)": sens["p_ge1"].map(pct),
        "EL": sens["el_empirical"].map(pct),
    }), hide_index=True, width="stretch")
    st.caption({
        "hurdat": "Earlier starts add more history but include the pre-satellite era, when storms that stayed at "
                  "sea were missed and intensities are coarser. Rates also drift with multidecadal cycles.",
        "ibtracs": "USA-agency winds outside the Atlantic are sparse before the satellite era (and before about "
                   "1980 in the Southern Hemisphere): storms with no wind on record never trigger, so early "
                   "windows understate the rate.",
        "quakes": "Earlier starts add history but the catalog is less complete: before the 1960s it reliably holds "
                  "only the larger (≈M7+) events, and early magnitudes and depths are less certain.",
    }[dataset])


def render_live() -> None:
    with st.container(horizontal=True, vertical_alignment="bottom"):
        level = st.selectbox("Feed", list(FEED_LEVEL_LABELS), index=1, key="feed_level",
                             format_func=FEED_LEVEL_LABELS.get, width=180)
        period = st.segmented_control("Period", qk.FEED_PERIODS, default="week", key="feed_period",
                                      required=True, format_func=str.title)
        st.button("Refresh", icon=":material/refresh:", on_click=live_feed.clear,
                  help="Fetch the feed now instead of waiting for the 5-minute cache to expire.")
    try:
        feed, generated, fetched = live_feed(level, period)
    except Exception as e:  # network, HTTP or JSON error
        st.error(f"Couldn't fetch the USGS feed: {e}", title="Feed unavailable")
        return

    quake_boxes = [b for b in ss.saved_boxes if b.peril == "earthquake"]
    checked = check_live(feed, quake_boxes)
    n_trig = int((checked.status == STATUS_TRIGGERS).sum())
    n_in = int((checked.status == STATUS_BELOW).sum())

    c1, c2, c3 = st.columns(3)
    c1.metric("Events in feed", len(checked))
    c2.metric("Would trigger a saved box", n_trig)
    c3.metric("In a saved box, below trigger", n_in)
    gen_txt = f"generated {generated:%Y-%m-%d %H:%M} UTC" if generated is not None else "generation time unknown"
    st.caption(f"USGS {FEED_LEVEL_LABELS[level]} feed, past {period}: {gen_txt}; fetched {fetched:%H:%M:%S} UTC, "
               "cached for 5 minutes. Checked against "
               f"{len(quake_boxes)} saved earthquake box{'es' if len(quake_boxes) != 1 else ''}.")

    m = folium.Map(location=(25, -170), zoom_start=2, tiles=TILES, control_scale=True, world_copy_jump=True)
    fg_boxes = folium.FeatureGroup(name="Saved boxes")
    for b in quake_boxes:
        box_layer(b.polygon, tooltip=escape(f"{b.name}: {b.describe()}"), group=fg_boxes)
    fg_boxes.add_to(m)
    fg_ev = folium.FeatureGroup(name="Events")
    ordered = checked.assign(_o=checked.status.map(STATUS_ORDER)).sort_values(["_o", "mag"], ascending=[False, True])
    for r in ordered.itertuples():
        tip = (f"<b>M{r.mag:.1f}</b> {escape(r.place)}<br>{r.time:%Y-%m-%d %H:%M} UTC · depth {r.depth_km:.0f} km"
               f"<br><b>{r.status}</b>" + (f": {escape(r.boxes)}" if r.boxes else ""))
        folium.CircleMarker(ll(r.lon, r.lat), radius=quake_radius(r.mag), color="#ffffff", weight=1,
                            fill=True, fill_color=STATUS_COLORS[r.status],
                            fill_opacity=0.9 if r.status != STATUS_OUTSIDE else 0.5,
                            tooltip=folium.Tooltip(tip)).add_to(fg_ev)
    fg_ev.add_to(m)
    st_folium(m, key="live_map", height=480, use_container_width=True, returned_objects=[])
    legend([(STATUS_COLORS[s], "dot", s) for s in (STATUS_TRIGGERS, STATUS_BELOW, STATUS_OUTSIDE)]
           + [("#191919", "line", "saved box")])

    st.markdown("#### Events")
    show = checked.assign(_o=checked.status.map(STATUS_ORDER)).sort_values(["_o", "time"], ascending=[True, False])
    st.dataframe(pd.DataFrame({
        "Status": show["status"],
        "Saved boxes": show["boxes"],
        "Payout": show["payout"] * 100,
        "Magnitude": show["mag"],
        "Place": show["place"],
        "Time (UTC)": show["time"].dt.strftime("%Y-%m-%d %H:%M"),
        "Depth (km)": show["depth_km"].round(0),
        "USGS": show["url"],
    }), hide_index=True, width="stretch", column_config={
        "Payout": st.column_config.NumberColumn(format="%d%%"),
        "Magnitude": st.column_config.NumberColumn(format="M%.1f"),
        "Depth (km)": st.column_config.NumberColumn(format="%d"),
        "USGS": st.column_config.LinkColumn(display_text="event page"),
    })

    st.markdown("#### Saved boxes")
    st.caption("Save a box from the Trigger Explorer to add it here. Hurricane boxes are kept but not checked "
               "against this feed. Saved boxes last for this browser session.")
    if ss.saved_boxes:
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
    else:
        st.info("No saved boxes.")
        if st.button("Restore example boxes", icon=":material/restart_alt:"):
            ss.saved_boxes = default_saved_boxes()
            st.rerun()


# ---------------------------------------------------------------------------
# Tabs: only the open tab's body runs (the Live tab makes a network call)
# ---------------------------------------------------------------------------
tab_explore, tab_live, tab_method = st.tabs(["Trigger Explorer", "Live Quakes", "Methodology"],
                                            on_change="rerun", key="tab")
if tab_explore.open:
    with tab_explore:
        render_explorer()
if tab_live.open:
    with tab_live:
        render_live()
if tab_method.open:
    with tab_method:
        st.markdown((Path(__file__).parent / "METHODOLOGY.md").read_text(encoding="utf-8"))
