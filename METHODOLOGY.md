# Methodology

Status: Phase 5 (global cyclones, share links, charts). Sections marked *TBD* are filled in as later phases introduce assumptions.

## 1. Purpose and scope

A historical, transparent explorer for parametric catastrophe triggers. It answers "how often would this
box-and-threshold trigger have paid out in the observed record?" It is **illustrative, not a pricing model**:
no stochastic catalog, no wind field, no insured-loss modeling.

## 2. Data sources

| dataset | source | revision used | notes |
|---|---|---|---|
| Atlantic hurricanes | NOAA NHC HURDAT2, https://www.nhc.noaa.gov/data/#hurdat | `hurdat2-1851-2025-092326.txt` (1851–2025) | pinned in `src/config.py`; download URL, size, SHA-256 and date are recorded in `data/raw/README.md` by `scripts/build_data.py` |

| Earthquakes | USGS ComCat, https://earthquake.usgs.gov/fdsnws/event/1/ | every event with M ≥ 5.0 and `eventtype=earthquake`, 1900-01-01 to the build date | ComCat changes as events are revised; the query and download time are recorded in `data/raw/README.md` and `data/raw/comcat/chunks.json` |
| Global tropical cyclones | NOAA NCEI IBTrACS v04r01, per-basin CSVs (EP, WP, NI, SI, SP, SA) | the files current on the build date | the North Atlantic is excluded (HURDAT2 covers it); IBTrACS is updated continually, so the download time is recorded in `data/raw/README.md` |
| Live earthquakes | USGS real-time GeoJSON summary feeds | fetched by the app on demand, cached 5 minutes | not stored |

Everything in `data/` is produced by `scripts/build_data.py`; nothing is hand-edited. The processed parquet
files are committed to the repository (so the app can be deployed without the raw downloads); the raw files
are not. The live feed is the
one exception to "all data comes from the build script": it is real-time by definition.

### 2.1 HURDAT2 parsing rules

- One row per best-track fix (`data/processed/hurdat_atl.parquet`); one row per storm with bounding box and
  lifetime stats (`hurdat_atl_storms.parquet`, used only for fast prefiltering and display).
- Times are UTC (HURDAT2 is reported in UTC). Fixes are mostly 6-hourly (00/06/12/18Z) with extra
  off-synoptic fixes at landfall and peak intensity.
- Latitude `N` → positive, `S` → negative; longitude `W` → negative, `E` → positive. A handful of fixes are
  recorded as `0.0W`/`0.0E` and parse to 0.
- Missing values: the documented sentinel `-999`, and `-99` (used for unknown wind in a few early records),
  are both converted to NaN. Fixes with NaN wind are kept (their position is still valid).
- `record_id = "L"` marks landfall. Status codes are kept as-is (`HU`, `TS`, `TD`, `EX`, `SD`, `SS`, `LO`, `WV`, `DB`).
- Wind radii (34/50/64 kt by quadrant, 2004+) and radius of maximum wind (2021+) are parsed but **not used**.
- The parser validates that each storm has exactly the number of data lines its header declares, and fails
  loudly otherwise.
- Wind is 1-minute sustained at 10 m, in knots; Saffir-Simpson thresholds in `src/config.py`
  (Cat 1 ≥ 64, 2 ≥ 83, 3 ≥ 96, 4 ≥ 113, 5 ≥ 137 kt). UI shows mph as kt × 1.15078.

### 2.2 IBTrACS rules (global tropical cyclones)

- **One wind convention.** Agencies report different averaging periods (1-minute in the US system,
  10-minute at WMO centres such as JMA and BoM), which are not comparable. Only `USA_WIND` is used:
  1-minute sustained wind in knots from JTWC (and NHC/CPHC in the East/Central Pacific), the same convention
  as HURDAT2, so Saffir-Simpson thresholds apply unchanged. Fixes without a USA wind keep their position but
  have unknown intensity, and a storm with no USA wind in the box never triggers. USA winds are sparse before
  the satellite era, especially in the Southern Hemisphere, so the default start year is 1980 and the earliest
  selectable is 1945.
- **Position** is IBTrACS's combined `LAT`/`LON`. Spur tracks are dropped; provisional tracks for recent storms
  are kept.
- **Status** comes from `USA_STATUS`, mapped to HURDAT-style codes (typhoon / super typhoon / tropical cyclone →
  `HU`, monsoon depression → `TD`). Where there's no USA status, IBTrACS `NATURE` is used: `TS` and `SS` are
  tropical; `ET`, `DS`, `NR` and `MX` (agencies disagree) are treated as non-tropical.
- **Landfall** = `USA_RECORD = "L"`.
- **Window.** The data runs to the build date, so statistics end at the last complete year. For Southern
  Hemisphere storms, the event year is the calendar year of the in-box maximum, not the cyclone season.

### 2.3 ComCat download rules

- ComCat silently stops at 20,000 events per query. The build script asks the `count` endpoint first and
  halves the time window until every chunk is under the cap, then fails loudly if a chunk still returns
  ≥ 20,000 rows. The current build uses 8 chunks and 107,251 events.
- Fields kept: id, origin time (UTC), longitude, latitude, depth (km), ComCat's preferred magnitude and its
  type, place description, and the USGS event-page URL. Duplicate ids across chunk edges are dropped.
- Place names are kept exactly as USGS publishes them (a few contain "?" in place of non-ASCII letters).

## 3. Hurricane trigger definition

Implemented in `src/geometry.py` and `src/triggers.py`.

**Geometry: storm center vs. polygon.** Only the best-track *center* is used; there is no wind field.
Polygons are in plain lon/lat degrees (planar). Between consecutive fixes, position and wind are
interpolated **linearly in time** (fixes are ~6 h apart; a straight line in lon/lat is adequate at that
spacing and these latitudes).

**Segment test, exact clipping.** Every segment between consecutive fixes is tested against the polygon,
so storms that cross the box between fixes (both endpoints outside) are caught. Each intersecting segment
is clipped exactly to the polygon, giving the fraction intervals of the segment that lie inside. Because
wind is linear along a segment, its maximum over an interval occurs at an interval endpoint, so evaluating
the entry/exit points and any fixes inside gives the *exact* maximum. This is the limit of the plan's
"densify every 15 minutes" approach and cannot miss a short corner clip between samples.

**Intensity at crossing = maximum interpolated wind inside the box**, never the storm's lifetime peak.
Example: Ian (2022) peaked at 140 kt offshore; a Fort Myers box that excludes that point sees ~130 kt.

**Status filter (default on).** Only tropical/subtropical phases count: `HU`, `TS`, `TD`, `SS`, `SD`.
`EX`, `LO`, `WV`, `DB` are excluded. Between fixes, a point takes the status of the *nearer fix in time*
(first half of a segment → start fix, second half → end fix). The filter can be turned off.

**Missing wind.** A segment endpoint with missing wind makes interpolated winds on that segment unknown;
known fix values are still used. A storm can cross the box with unknown intensity — it then never pays.

**Event date and year.** The event is dated at the time of the in-box maximum wind (entry time if wind is
unknown). The year of that moment is the event year, so a storm straddling New Year counts once, in the
year it hit the box.

**Landfall flag.** `landfall_in_box` is true if a fix with `record_id = "L"` lies inside the polygon.
Informational only; triggering is box-based, not landfall-based.

**Payout.** A ladder is a list of (threshold, payout) tiers; payout = the payout of the highest tier whose
threshold the intensity meets (≥), else 0. Payouts are fractions of principal in (0, 1]. A simple trigger
is a one-tier ladder paying 100%. Hurricane thresholds are Saffir-Simpson lower bounds in knots
(Cat 1 ≥ 64, 2 ≥ 83, 3 ≥ 96, 4 ≥ 113, 5 ≥ 137).

**Antimeridian.** IBTrACS keeps tracks continuous across 180° (a storm may sit at 182°E), the quake feed
uses −180…180, and a drawn box can extend past ±180. Every box is therefore also tested shifted by ±360°
of longitude. Away from the date line the shifted copies never match anything; near it, all three
conventions agree (tested with a synthetic track and with Cyclone Winston over Fiji, 2016).

### 3.1 How results are displayed

- Map colour = Saffir-Simpson category of the **in-box** maximum wind, not the lifetime peak. The event
  table shows both, so you can see how much intensity a storm lost (or gained) before reaching the box.
- Drawn shapes are read as GeoJSON (lon, lat); self-intersecting shapes are repaired and shapes drawn on a
  repeated world copy are shifted back into −180…180.
- Links to NHC Tropical Cyclone Reports are given for named Atlantic storms from 1995 on, where the report URL
  pattern is reliable.
- **Share links.** Every control is mirrored in the page address, plus a drawn box (`poly`, vertices rounded to
  0.001°) and a payout ladder (`lad_hu` / `lad_eq`). Opening the address reproduces the view.
- **Sensitivity chart.** λ̂ (dot) and its 95% Garwood interval (band) for each start year.

## 4. Earthquake trigger definition

Implemented in `src/geometry.py` (`quake_crossings`) and `src/triggers.py` (`apply_quake_trigger`).

- **Geometry: epicenter in polygon.** An earthquake is in the box if its epicenter lies inside or on the edge
  of the polygon. No shaking footprint or rupture extent is modeled: a great earthquake just outside the box
  pays nothing.
- **Depth filter.** The hypocenter depth must be ≤ the chosen maximum (default 100 km). Deep earthquakes
  cause far less surface shaking. Events with unknown depth fail any depth limit.
- **Intensity = magnitude** as reported by ComCat: its *preferred* magnitude, whatever its type (Mw, Mww,
  mb, Ms, ML…). Different magnitude types are not converted to a common scale. For large events the
  preferred magnitude is almost always a moment magnitude; for older or smaller events it may be mb or Ms,
  which saturate for very large earthquakes.
- **Payout.** The same ladder rule as hurricanes, with magnitude thresholds (e.g. M7.0 → 25%, M7.5 → 50%,
  M8.0 → 100%).
- **Event year** = UTC year of the origin time. Aftershocks count as separate events; the annual 100% cap on
  expected loss (§5) stops a mainshock-aftershock sequence from paying more than once in a year. Example:
  the 1923 Kanto earthquake (M7.96) and its M7.85 aftershock the next day both trigger the Tokyo preset at
  M7; the uncapped EL counts them twice, the capped EL once.
- **Window.** The catalog runs to the build date, so the current, incomplete year is left out: statistics
  end at the last complete year.

### 4.1 Live check

The Live tab compares USGS's real-time feed (M4.5+ past week by default) with the user's saved earthquake
boxes. Each event is labelled *triggers* (inside a box and meets its trigger, including the depth limit),
*in box, below trigger* (epicenter inside but too small or too deep), or *outside saved boxes*. An event
inside several boxes lists all of them; the payout shown is the largest. Real-time magnitudes and locations
are preliminary and are often revised in the hours after an event.

Saved boxes live in the browser session only. The four earthquake presets are pre-loaded as examples
(M7.0+, depth ≤ 100 km). Hurricane boxes can be saved but are not checked against the quake feed.

## 5. Statistics

Implemented in `src/stats.py`. Window `[start_year, end_year]`; end year = latest year in the data.
**T = end_year − start_year + 1** counts every year, including years with no events. n = number of
triggering events whose event year is in the window.

| quantity | formula |
|---|---|
| Annual rate | λ̂ = n / T |
| 95% CI (Garwood, exact Poisson) | lower = χ²₀.₀₂₅(2n) / 2T (0 if n = 0); upper = χ²₀.₉₇₅(2n + 2) / 2T |
| P(≥1 trigger in a year) | 1 − exp(−λ̂); bounds map the CI the same way |
| Empirical annual frequency | (# years with ≥1 trigger) / T |
| **EL, empirical (primary)** | for each year, sum payouts, **cap at 100%**; mean over all T years |
| EL, Poisson-style (secondary) | Σ payouts / T, uncapped |
| Illustrative spread | EL × {2, 3, 4} |

The Poisson EL is always ≥ the empirical EL; they differ only when a year has payouts summing above
100% (a bond can lose its principal only once). The spread range is an **illustration** of typical
market multiples, **not a price**: real spreads depend on modeled (not historical) EL, market
conditions, liquidity and investor appetite.

**Sensitivity.** All statistics are recomputed for start years 1851, 1900, 1950, 1966 (start of routine
satellite coverage) and 1980.

## 6. Known limitations

- **Pre-satellite undercount.** HURDAT2 before ~1966 (satellite era) and especially before ~1900 misses or
  under-estimates storms that stayed at sea; intensities in early decades are coarse (often 5–10 kt steps).
- **Storm center only**; no wind field. A Cat 5 passing just outside the box pays nothing; a storm whose
  center clips an unpopulated corner of the box pays in full. (Example: the 1935 Labor Day hurricane
  triggers the Miami preset because the box's southwest corner covers Florida Bay.)
- **Linear interpolation** of position and wind between ~6-hourly fixes. Interpolated intensities can sit
  just above or below a threshold (e.g. 97.7 kt vs. the 96 kt Cat 3 bound), so near-threshold events are
  fragile.
- **Small samples.** Small boxes give single-digit n; the Garwood CI is wide and should be read first.
- **Stationarity.** The rate is assumed constant over the window; climate trends and multidecadal cycles
  are ignored. The start-year sensitivity table shows how much this matters.
- **Earthquake catalog completeness.** The M5+ catalog is reasonably complete for about M7+ from 1900 and
  for M6+ from the 1960s; earlier small events are missing and early magnitudes, locations and depths are
  less certain. The earthquake sensitivity table uses start years 1900, 1950, 1964, 1973 and 2000.
- **Magnitude types** are mixed (see §4).
- **Real deals differ.** Actual parametric bonds use calculation agents, specific reporting sources and
  timing rules, and often modeled-loss or wind-field indices; none are replicated here.

## 7. Validation — *TBD (Phase 6)*

## 8. Changelog

- 2026-12-04 — Phase 5: IBTrACS global cyclones with USA-agency winds (§2.2), antimeridian handling (§3), share links and sensitivity chart (§3.1).
- 2026-12-04 — Phase 4: ComCat M5+ catalog (§2.3), earthquake trigger and live check (§4), limitations expanded.
- 2026-12-04 — Phase 3: Streamlit hurricane explorer; display conventions documented (§3.1). No modeling changes.
- 2026-12-04 — Phase 2: crossing geometry (exact segment clipping), trigger ladder, statistics (§3, §5); limitations expanded.
- 2026-12-04 — Phase 1: HURDAT2 Atlantic parser and data build; parsing rules documented (§2.1).
