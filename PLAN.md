# Cat-in-a-Box: Parametric Trigger Explorer — Build Plan

## 1. What this is

An interactive web app for designing and pricing **parametric catastrophe triggers** from history.

The user:
1. Draws a box/polygon on a map
2. Picks a peril (hurricane or earthquake) and a trigger rule (min Saffir-Simpson category / wind; or min magnitude + max depth)
3. Optionally defines a payout ladder (e.g. Cat 3 → 25%, Cat 4 → 50%, Cat 5 → 100%)
4. Chooses a historical window (start year)

The app returns:
- Every historical event that would have triggered, drawn on the map, with date, intensity at crossing, and payout
- Annual trigger rate λ with a confidence interval
- P(≥1 trigger per year)
- Expected loss (EL), annualized
- An implied spread range at typical market multiples (2x–4x EL)
- A timeline of triggering years

Plus a **Live tab**: real-time USGS earthquakes, checked against the user's saved boxes ("would this event have triggered your bond?").

**Non-goals:** no fake portfolios, no proprietary cat model emulation, no insured-loss modeling. History-based, honest, transparent.

---

## 2. Stack

- **Python 3.11+**
- **Streamlit** — UI and deployment (Streamlit Community Cloud, free, shareable link)
- **streamlit-folium + folium** (with `folium.plugins.Draw`) — map and polygon drawing
- **Shapely 2.x** — geometry (segment–polygon intersection)
- **pandas / pyarrow** — data and parquet caching
- **scipy** — chi-square quantiles for Poisson CIs
- **requests** — USGS API and feeds
- **pytest** — tests

Later option: port the frontend to Leaflet + Turf.js as a static site if a slicker, backend-free version is wanted.

---

## 3. Repo layout

```
cat-in-a-box/
├── app.py                      # Streamlit entry point
├── src/
│   ├── __init__.py
│   ├── hurdat.py               # download + parse HURDAT2 → tracks parquet
│   ├── quakes.py               # USGS ComCat historical query + realtime feed
│   ├── geometry.py             # track interpolation, polygon crossing, intensity at crossing
│   ├── triggers.py             # trigger rules, payout ladder, event → payout
│   ├── stats.py                # λ, Poisson CI, P(≥1), EL (empirical + Poisson)
│   ├── presets.py              # saved example boxes (Miami, Tokyo, etc.)
│   └── config.py               # thresholds, URLs, constants
├── scripts/
│   └── build_data.py           # one-shot: fetch + parse + cache all datasets
├── data/
│   ├── raw/                    # downloaded source files (gitignored except a README)
│   └── processed/              # parquet outputs (gitignored; rebuilt by script)
├── tests/
│   ├── test_hurdat.py
│   ├── test_geometry.py
│   ├── test_triggers.py
│   └── test_stats.py
├── METHODOLOGY.md              # assumptions, formulas, limitations — kept updated
├── README.md                   # what it is, how to run, screenshots
├── requirements.txt
└── .gitignore
```

Reproducibility rules:
- All data comes from `scripts/build_data.py`; nothing hand-edited in `data/`.
- Pin package versions in `requirements.txt`.
- Record the dataset version/date downloaded in `data/raw/README.md`.
- Every formula in code is documented in `METHODOLOGY.md`.

---

## 4. Data

### 4.1 Hurricanes — NOAA HURDAT2

- Source page: https://www.nhc.noaa.gov/data/#hurdat
- Files: Atlantic (1851–present) and Northeast/North Central Pacific (1949–present). Find the current file links on that page; filenames include a revision date.
- **Format** (comma-separated, fixed fields, whitespace-padded):
  - **Header line** per storm: `AL092022, IAN, 41,` → basin+number+year, name, number of data lines following
  - **Data lines**: `YYYYMMDD, HHMM, record_id, status, lat, lon, max_wind_kt, min_pressure_mb, [wind radii...]`
    - `record_id`: blank or a code; `L` = landfall
    - `status`: `HU` hurricane, `TS` tropical storm, `TD`, `EX` extratropical, `SD`, `SS`, `LO`, `WV`, `DB`
    - lat like `28.0N`, lon like `94.8W` → convert to signed floats (W and S negative)
    - Missing values are `-999`
    - Wind-radii fields (34/50/64 kt by quadrant) exist from 2004; radius of max wind from 2021 — parse but don't depend on them for MVP

**Output schema** (`data/processed/hurdat_atl.parquet`, one row per fix):

| column | type | notes |
|---|---|---|
| storm_id | str | e.g. AL092022 |
| name | str | |
| year | int | |
| datetime | datetime64 (UTC) | |
| record_id | str | `L` for landfall |
| status | str | |
| lat | float | |
| lon | float | signed |
| wind_kt | float | NaN if -999 |
| pressure_mb | float | NaN if -999 |

### 4.2 Saffir-Simpson thresholds (1-minute sustained wind, knots)

| Category | kt |
|---|---|
| TS | 34–63 |
| 1 | 64–82 |
| 2 | 83–95 |
| 3 | 96–112 |
| 4 | 113–136 |
| 5 | ≥137 |

Store in `config.py`. Use knots internally; show mph in the UI as well (1 kt = 1.15078 mph).

### 4.3 Earthquakes — USGS ComCat

- Historical query API: `https://earthquake.usgs.gov/fdsnws/event/1/query`
  - Params: `format=geojson`, `starttime`, `endtime`, `minmagnitude`, `minlatitude/maxlatitude/minlongitude/maxlongitude`, `orderby=time`
  - Hard limit of 20,000 events per query → query by polygon bounding box with `minmagnitude ≥ 5.0`, chunk by time range if needed
  - Then filter exactly by polygon in Shapely
- Real-time feeds (GeoJSON summary): `https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/{level}_{period}.geojson`
  - e.g. `4.5_day`, `significant_week`, `all_hour`
  - Cache with a short TTL (`st.cache_data(ttl=300)`)

Fields to keep: time (UTC), mag, magType, depth_km, lat, lon, place, url (USGS event page).

Note: catalog completeness for M5+ globally is decent from the mid-20th century onward; earlier is spotty. Expose the start-year control for quakes too.

### 4.4 Later: IBTrACS (global tropical cyclones)

Phase 5 only. NOAA's merged global dataset (Japan typhoons, Australian cyclones, Indian Ocean). Different wind-averaging conventions across agencies (1-min vs 10-min) — must normalize or restrict to the USA agency wind column. Watch for antimeridian crossings in the Pacific.

---

## 5. Core logic spec

### 5.1 Hurricane crossing (`geometry.py`)

Input: one storm's fixes (sorted by time), a polygon.

1. Build segments between consecutive fixes.
2. For each segment, test `LineString([p_i, p_{i+1}]).intersects(polygon)`.
3. For intersecting segments, compute intensity inside the box:
   - Densify the segment (e.g. every 15 minutes of track time), linearly interpolating lat, lon, wind.
   - Keep the densified points that fall inside the polygon.
   - **Intensity at crossing = max interpolated wind among points inside the polygon.**
   - Also handle the case where both endpoints are outside but the segment passes through (densification covers it).
4. Return per storm: `triggered_geometry: bool`, `max_wind_in_box`, `entry_time`, `entry_point`, `status_in_box`.

Rules:
- Use the storm's intensity **inside the box**, never its lifetime peak.
- Option (default ON): only count fixes with tropical status (`HU`, `TS`, `TD`, `SS`, `SD`); exclude `EX`, `LO`, `WV`, `DB`. Document this.
- Lat/lon linear interpolation is fine at 6-hour spacing for this purpose. Note it in the methodology.

### 5.2 Earthquake crossing

Event triggers geometrically if the epicenter point is inside the polygon and `depth_km ≤ max_depth`.

### 5.3 Trigger and payout (`triggers.py`)

- **Simple trigger:** payout = 100% if intensity ≥ threshold else 0.
- **Ladder:** list of `(threshold, payout_pct)` sorted ascending; payout = highest tier met.
- Hurricane intensity = max wind in box (kt); quake intensity = magnitude.

Return a DataFrame of triggering events: `event_id, name, date, year, intensity, category/mag, payout_pct`.

### 5.4 Statistics (`stats.py`)

Let T = number of years in the window (`end_year − start_year + 1`), n = number of triggering events.

- **Annual rate:** λ̂ = n / T
- **Poisson 95% CI (Garwood):**
  - lower = `chi2.ppf(0.025, 2n) / 2 / T` (0 if n = 0)
  - upper = `chi2.ppf(0.975, 2n + 2) / 2 / T`
- **P(≥1 trigger in a year):** `1 − exp(−λ̂)` (also give the CI-mapped bounds)
- **Empirical annual trigger frequency:** (# years with ≥1 trigger) / T — show alongside the Poisson version
- **Expected loss, empirical (primary):**
  - For each year, sum payouts of triggering events, **cap at 100%** (a bond can only lose its principal once)
  - EL = mean over all T years (years with no events count as 0)
- **Expected loss, Poisson-style (secondary):** Σ payouts / T (uncapped) — show it and explain why it's ≥ the capped version
- **Implied spread range:** EL × {2, 3, 4} → "at a 2x–4x multiple, this trigger might price around X%–Y%". Label it clearly as illustrative, not a price.
- **Sensitivity:** recompute λ̂ and EL for start years {1851, 1900, 1950, 1966 (satellite era), 1980}; show as a small table/chart.

### 5.5 Presets (`presets.py`)

Ship a few polygons so the app is fun immediately:
- Miami-Dade / South Florida box
- Tampa Bay
- Houston / Galveston
- New Orleans
- Puerto Rico
- Tokyo region (quake)
- Los Angeles / San Francisco Bay (quake)
- Mexico City region (quake)

Define as lists of (lon, lat) tuples. Keep them simple rectangles at first.

---

## 6. App spec (`app.py`)

### Layout
- **Sidebar:**
  - Peril: Hurricane / Earthquake
  - Preset dropdown (or "Custom — draw on map")
  - Trigger: category slider (hurricane) or min magnitude + max depth (quake)
  - Payout: Simple (100%) / Ladder (editable table via `st.data_editor`)
  - Start year slider; end year = latest in data
  - Toggle: tropical-status-only (hurricane)
- **Main, Tab 1 "Trigger Explorer":**
  - Map: drawn/preset polygon; triggering tracks colored by category (or quake circles sized by magnitude); non-triggering tracks that crossed the box at lower intensity in light gray (toggle)
  - Metric cards: n events, λ̂ (with CI), P(≥1/yr), EL (empirical), implied spread range
  - Table of triggering events (sortable), with landfall flag and link to NHC/USGS page where available
  - Timeline chart: triggering events by year (bar or strip)
  - Sensitivity table by start year
- **Main, Tab 2 "Live Quakes":**
  - Map of USGS feed events (selectable period)
  - For each event, flag if it falls inside any saved box and meets that box's trigger
  - Auto-refresh button; cache TTL 5 minutes
- **Main, Tab 3 "Methodology":**
  - Render `METHODOLOGY.md`

### Saved boxes
- Store in `st.session_state` (list of dicts: name, peril, polygon, trigger, ladder)
- "Copy share link": encode polygon + trigger into URL query params (`st.query_params`); load from them on startup

### Performance
- Load parquet once with `st.cache_data`
- Prefilter storms by polygon bounding box before doing Shapely intersection
- Precompute a `storm_bbox` table during the data build

---

## 7. Build phases (with acceptance criteria)

### Phase 0 — Scaffold (≈30 min)
- Repo, venv, `requirements.txt`, `.gitignore`, empty modules, README stub
- **Done when:** `streamlit run app.py` shows a blank page; `pytest` runs.

### Phase 1 — HURDAT2 parser (≈1–2 hrs)
- `scripts/build_data.py` downloads the Atlantic file to `data/raw/`, parses to parquet
- **Tests:**
  - Total storm count matches the number of header lines
  - Each storm's fix count matches its header count
  - Spot checks: Andrew 1992 (AL041992) reaches ≥ 145 kt; Katrina 2005 (AL122005) present; Ian 2022 (AL092022) present with a landfall `L` record
  - Western hemisphere longitudes negative; no -999 left in numeric columns
- **Done when:** parquet loads, tests pass.

### Phase 2 — Geometry + triggers + stats, no UI (≈2–3 hrs)
- Implement `geometry.py`, `triggers.py`, `stats.py`
- **Tests (synthetic):**
  - Straight track passing through a square: detected; endpoints both outside but crossing: detected
  - Track entirely outside: not detected
  - Intensity at crossing = interpolated value, not lifetime max (track that weakens before entering)
  - Ladder payout picks the highest tier met
  - EL annual cap: two 100% events in one year → that year contributes 1.0, not 2.0
  - Garwood CI: n = 0 gives lower = 0; known values match scipy reference
- **Tests (real):** a South Florida box with Cat 3+ since 1900 returns Andrew 1992; a Louisiana box returns Katrina 2005
- **Done when:** a notebook or script prints a results table for the Miami preset.

### Phase 3 — Streamlit MVP: hurricane tab (≈3–4 hrs)
- Map with draw tool + presets, sidebar controls, metric cards, event table, tracks on map, timeline
- **Done when:** you can draw a box over Miami, set Cat 3+, and see hits, λ, EL, and tracks within ~2 seconds.

### Phase 4 — Earthquakes + Live tab (≈2–3 hrs)
- ComCat historical fetch for presets (cache to parquet), quake mode in Tab 1
- Live Quakes tab with saved-box check
- **Done when:** the Tokyo preset shows historical M7+ hits; the Live tab renders current USGS events and flags any inside a saved box.

### Phase 5 — Polish + depth (optional, ≈1 day)
- Sensitivity-by-start-year chart
- Share links via query params
- Payout ladder editor
- Methodology tab
- IBTrACS global cyclones (normalize wind conventions; handle antimeridian)
- Deploy to Streamlit Community Cloud; add screenshots to the README

### Phase 6 — Validation case study (writing, ties into the primer)
- Pick one real public parametric deal (e.g. a World Bank / IBRD parametric cat bond for Jamaica, Mexico, Chile or the Philippines). **Verify the offering/summary documents are publicly accessible and describe the trigger box and modeled EL before committing.**
- Recreate the box and trigger in the app
- Compare historical EL vs the deal's modeled EL; explain the gap:
  - model vs history (stochastic catalog vs ~50–170 years of observations)
  - center-in-box vs wind-field/modeled-index triggers
  - era/data-quality bias
  - climate non-stationarity
- Write it up as a section in the FIG primer

---

## 8. METHODOLOGY.md outline

1. Purpose and scope (historical, illustrative, not a pricing model)
2. Data sources, versions, download dates
3. Hurricane trigger definition: center-in-polygon, interpolation method, intensity-at-crossing rule, status filter
4. Earthquake trigger definition: epicenter-in-polygon, depth filter, magnitude type caveat
5. Statistics: λ, Garwood CI, P(≥1), empirical EL with annual cap, Poisson EL, implied spread multiples
6. Known limitations:
   - Pre-satellite undercount (hurricanes) / catalog completeness (quakes)
   - No wind field; storm center only
   - Linear interpolation
   - Small-sample noise for small boxes
   - Stationarity assumption (climate trends ignored)
   - Real parametric bonds use calculation agents and precise reporting rules not replicated here
7. Validation results (Phase 6)
8. Changelog

---

## 9. Pitfalls checklist

- [ ] Using lifetime peak instead of intensity inside the box
- [ ] Missing fast storms that cross between 6-hour fixes (must test segments)
- [ ] Forgetting longitude sign (W = negative)
- [ ] Counting extratropical/remnant phases as hurricanes
- [ ] EL not capped at 100% per year
- [ ] Dividing by the number of years *with events* instead of total years T
- [ ] ComCat 20k-event limit silently truncating results
- [ ] Shapely `(lon, lat)` vs folium `(lat, lon)` order mix-ups — the most likely bug; convert at one boundary only
- [ ] Antimeridian (only matters for IBTrACS / Pacific)
- [ ] Presenting the implied spread as a price rather than an illustration

---

## 10. Instructions for Claude Code

Paste this section as the opening prompt (or put it in `CLAUDE.md`):

> Build the project described in PLAN.md, phase by phase. Do not start a phase until the previous phase's tests pass. For each phase: write the tests first where specified, implement, run `pytest`, and stop for my review with a short summary of what was built and any decisions made. Keep all data acquisition in `scripts/build_data.py` — never hand-edit files in `data/`. Use `(lon, lat)` order everywhere inside `src/` and convert to `(lat, lon)` only at the folium boundary in `app.py`. Update METHODOLOGY.md whenever a modeling assumption is introduced or changed. Pin dependency versions. Start with Phase 0 and Phase 1.

Review gates (you verify):
- After Phase 1: open the parquet, eyeball Andrew and Ian tracks
- After Phase 2: sanity-check the Miami Cat 3+ list against what you know historically
- After Phase 3: use it yourself for 10 minutes; note anything confusing
- After Phase 4: check the Live tab against the USGS website for the same period
