# Methodology

## 1. Scope

The app asks one question: in the observed record, how often would a given box-and-threshold trigger have
paid? It counts history. It is not a pricing model: there is no stochastic event catalog, no wind or
shaking footprint, and no insured-loss model.

## 2. Data

| Dataset | Source | Version | Notes |
|---|---|---|---|
| Atlantic hurricanes | NOAA NHC HURDAT2, https://www.nhc.noaa.gov/data/#hurdat | `hurdat2-1851-2025-092326.txt` (1851–2025) | Revision pinned in `src/config.py` |
| Cyclones in other basins | NOAA NCEI IBTrACS v04r01, one CSV per basin (EP, WP, NI, SI, SP, SA) | Files current on the build date | North Atlantic left out; HURDAT2 covers it |
| Earthquakes | USGS ComCat, https://earthquake.usgs.gov/fdsnws/event/1/ | Every `eventtype=earthquake` with M ≥ 5.0, 1900-01-01 to the build date | USGS revises events over time |
| Live earthquakes | USGS real-time GeoJSON feeds | Fetched by the app, cached 5 minutes | Not stored |

`scripts/build_data.py` downloads every dataset except the live feed and writes `data/processed/*.parquet`.
Nothing in `data/` is edited by hand. The processed files are in git so the app can be deployed without
the 315 MB of raw downloads. `data/raw/README.md` records each raw file's URL, size, SHA-256 and
download time.

### 2.1 HURDAT2

- One row per best-track fix, plus one row per storm with its bounding box (used to skip storms that can't
  reach a box) and lifetime figures for display.
- Times are UTC. Fixes come every 6 hours, with extra fixes at landfall and peak intensity.
- `N` and `E` are positive, `S` and `W` negative. A few fixes read `0.0W` or `0.0E` and become 0.
- `-999` (missing) and `-99` (unknown wind in some early records) become empty values. A fix without a
  wind keeps its position.
- `record_id = "L"` marks a landfall.
- Wind radii (from 2004) and radius of maximum wind (from 2021) are parsed but not used.
- The parser stops with an error if a storm's line count doesn't match its header.
- Wind is the 1-minute sustained wind at 10 m, in knots. Saffir-Simpson categories start at 64, 83, 96,
  113 and 137 kt. The app shows mph as kt × 1.15078.

### 2.2 IBTrACS

- **Wind.** Agencies average wind over different periods: 1 minute in the US system, 10 minutes at WMO
  centres such as JMA and BoM. The two aren't comparable, so only `USA_WIND` is used: the 1-minute wind in
  knots from JTWC (and NHC/CPHC in the East and Central Pacific). That is HURDAT2's convention, so the same
  category thresholds apply.
- **Missing wind.** A fix without a USA wind keeps its position but has no intensity, and a storm without
  one in the box never triggers. USA winds are sparse before the satellite era, most of all in the
  Southern Hemisphere. The default start year is 1980 and the earliest is 1945.
- **Position** is the combined `LAT`/`LON`. Spur tracks are dropped. Provisional tracks for recent storms
  are kept.
- **Status** comes from `USA_STATUS`, mapped to HURDAT2 codes: typhoon, super typhoon and tropical cyclone
  become `HU`, monsoon depression `TD`. Without a USA status, IBTrACS `NATURE` decides: `TS` and `SS` count
  as tropical; `ET`, `DS`, `NR` and `MX` (agencies disagree) don't.
- **Landfall** is `USA_RECORD = "L"`.

### 2.3 ComCat

- ComCat stops at 20,000 events per query without saying so. The build script asks the `count` endpoint
  first and halves the time range until every piece is under the limit, then fails if a piece still
  returns 20,000 rows. The current build uses 8 queries for 107,251 events.
- Kept: id, origin time (UTC), longitude, latitude, depth (km), ComCat's preferred magnitude and its type,
  place, and the USGS event page. Ids repeated across query boundaries are dropped.
- Place names are as USGS publishes them; a few have "?" where a letter like Ō should be.

## 3. Cyclone trigger

Code: `src/geometry.py` and `src/triggers.py`. The rules are the same for HURDAT2 and IBTrACS.

**The storm centre, not its winds.** Only the best-track centre is used. A box is a polygon in plain
longitude/latitude degrees. Between fixes, position and wind are interpolated linearly in time, which is
close enough at 6-hour spacing.

**Every segment is tested.** Each segment between two fixes is checked against the polygon, so a storm
that crosses the box between fixes still counts. The segment is clipped exactly to the polygon. Wind
changes linearly along a segment, so its maximum inside the box is at an entry or exit point or at a fix,
and checking those points gives the exact maximum. Sampling every 15 minutes would only approximate this
and could miss a quick pass across a corner.

**Intensity is the strongest wind inside the box**, never the storm's lifetime peak. Ian (2022) peaked at
140 kt offshore; a Fort Myers box that leaves that point out sees about 130 kt.

**Tropical phases only (on by default).** Only `HU`, `TS`, `TD`, `SS` and `SD` count; `EX`, `LO`, `WV`
and `DB` don't. Between two fixes, a point takes the status of the nearer one in time. The filter can be
switched off.

**Missing wind.** If one end of a segment has no wind, winds along that segment are unknown, but the
known fix still counts. A storm can cross a box with no known intensity; it never pays.

**Date and year.** An event is dated at its strongest point in the box (or at entry if the wind is
unknown). That moment's year is the event year, so a storm spanning New Year counts once, in the year it
hit the box. For Southern Hemisphere storms this is the calendar year, not the cyclone season.

**Landfall.** `landfall_in_box` is true if a landfall fix lies in the box. It is shown for information;
the trigger doesn't depend on it.

**Payout.** A ladder is a list of (threshold, payout) tiers, and an event pays the payout of the highest
tier it reaches. Payouts are shares of principal, up to 100%. A simple trigger is one tier at 100%.
Cyclone tiers are Saffir-Simpson categories.

**The date line.** IBTrACS keeps tracks continuous across 180° (a storm can sit at 182°E), the quake feed
uses −180 to 180, and a drawn box can reach past ±180. So every box is also tested shifted 360° east and
west. Away from the date line the copies match nothing; near it, all three conventions agree. Tests cover
a synthetic track and Cyclone Winston over Fiji (2016).

### 3.1 Display

- Track colour shows the category of the wind inside the box. The event table shows both that and the
  lifetime peak, so you can see how much a storm weakened (or strengthened) before it arrived.
- Drawn shapes arrive as GeoJSON in (lon, lat). Self-intersecting shapes are repaired, and shapes drawn
  on a repeated copy of the world are moved back near −180 to 180.
- Named Atlantic storms from 1995 on link to their NHC Tropical Cyclone Report.
- **Share links.** The page address holds every setting, plus a drawn box (`poly`, to 0.001°) and a
  payout ladder (`lad_hu` or `lad_eq`). Opening the address restores the view.
- **Limits.** A drawn or shared box can cover at most 400 square degrees (about 20° × 20°) and have at
  most 100 corners. A ladder from a link can have at most 10 tiers. Larger boxes would let a single link
  hold a public server for a minute or more; regional boxes stay well inside the limit.

## 4. Earthquake trigger

Code: `quake_crossings` in `src/geometry.py` and `apply_quake_trigger` in `src/triggers.py`.

- **The epicentre must be in the box** (inside or on the edge). No rupture or shaking footprint is
  modelled, so a great earthquake just outside the box pays nothing.
- **Depth.** The hypocentre must be no deeper than the chosen maximum (100 km by default), because deep
  earthquakes shake the surface far less. An unknown depth fails a depth limit.
- **Intensity is the magnitude** ComCat lists as preferred, whatever its type (Mw, Mww, mb, Ms, ML…).
  Types aren't converted to one scale. Large events almost always carry a moment magnitude; older or
  smaller ones may carry mb or Ms, which understate the largest earthquakes.
- **Payout** follows the same ladder rule as cyclones, with magnitude tiers (for example M7.0 → 25%,
  M7.5 → 50%, M8.0 → 100%).
- **Year** is the UTC year of the origin time. Aftershocks are separate events; the annual cap on expected
  loss (§5) stops a sequence from paying more than 100% in a year. The 1923 Kanto earthquake (M7.96) and
  its M7.85 aftershock the next day both trigger the Tokyo preset at M7: the uncapped expected loss counts
  both, the capped one counts one.

### 4.1 Live check

The Live Quakes tab checks USGS's real-time feed (M4.5+, past week, by default) against your saved
earthquake boxes. Each event is marked *triggers* (in a box and meets its trigger, depth included),
*in box, below trigger* (epicentre inside, but too small or too deep) or *outside saved boxes*. An event
in several boxes lists them all and shows the largest payout. A "Why" column says which tier was reached,
what fell short (magnitude or depth), or how far the nearest saved box is (great-circle distance, §6.1). Real-time magnitudes and locations are
preliminary and often change within hours.

Saved boxes last until you close the tab. The four earthquake presets start out saved (M7.0+, depth
≤ 100 km). Hurricane boxes can be saved but aren't checked against the earthquake feed.

## 5. Statistics

Code: `src/stats.py`. The window runs from the chosen start year to the last complete year in the data.
**T** is the number of years in it, empty years included; **n** is the number of triggering events in it.

| Quantity | Formula |
|---|---|
| Annual rate | λ̂ = n / T |
| 95% CI (Garwood, exact Poisson) | lower = χ²₀.₀₂₅(2n) / 2T (0 when n = 0); upper = χ²₀.₉₇₅(2n + 2) / 2T |
| P(≥1 trigger in a year) | 1 − exp(−λ̂); the CI bounds go through the same formula |
| Empirical annual frequency | years with a trigger / T |
| **Expected loss (primary)** | each year's total payout, **capped at 100%**, averaged over all T years |
| Expected loss, uncapped | Σ payouts / T |
| Illustrative spread | expected loss × 2, 3 and 4 |

The uncapped figure is never below the capped one. They differ only when a year's payouts add up to more
than 100%, which a bond can't pay: it loses its principal once. The spread shows common market multiples
and is **not a price**. Real spreads rest on modelled expected loss, market conditions, liquidity and
investor demand.

**Sensitivity.** Everything is recomputed for several start years, shown as a chart and a table:
1851, 1900, 1950, 1966 and 1980 for HURDAT2; 1950, 1966, 1980 and 2000 for IBTrACS; 1900, 1950, 1964,
1973 and 2000 for earthquakes; plus the chosen start year.

## 6. Limitations

- **Early records are thin.** HURDAT2 misses or underrates storms that stayed at sea before about 1966,
  and especially before 1900; early intensities move in 5–10 kt steps. Outside the Atlantic, USA winds
  are sparse before the satellite era. The earthquake catalog is close to complete for M7+ from 1900 and
  for M6+ from the 1960s; early magnitudes, locations and depths are less certain.
- **Centre only.** A Cat 5 passing just outside the box pays nothing, and a storm whose centre clips an
  empty corner of the box pays in full. The 1935 Labor Day hurricane triggers the Miami preset because the
  box's southwest corner covers Florida Bay.
- **Interpolation.** Interpolated winds can land just either side of a threshold (97.7 kt against the
  96 kt Cat 3 line), so events near a threshold are fragile.
- **Small samples.** Small boxes give single-digit n. Read the confidence interval first.
- **A constant rate.** Each window assumes the rate doesn't change, ignoring climate trends and
  multidecadal cycles. The sensitivity chart shows how much that matters.
- **Mixed magnitude types** for earthquakes (§4).
- **Real deals differ.** Parametric bonds use a calculation agent, named reporting sources and timing
  rules, and often wind-field or modelled-loss indices. None of that is reproduced here.

### 6.1 Near misses (basis risk)

Code: `src/nearmiss.py`. The Explorer marks events that came close to paying, to show basis risk. They are
for teaching and never change any statistic. Each event gets at most one label, checked in this order:

| Label | Cyclones | Earthquakes |
|---|---|---|
| Outside the box | The eligible track reached the lowest trigger threshold within 50 km of the box but not inside it. The distance shown is the eligible track's closest approach to the box (0 if it entered the box weaker); with the tropical-phase filter on, extratropical parts don't count. | Epicentre within 50 km outside the box, magnitude at or above the lowest threshold, depth within the limit. |
| Too deep | — | Epicentre in the box and strong enough, but deeper than the limit (or depth unknown). |
| Just below | Crossed the box with an in-box wind up to 10 kt below the lowest threshold. | In the box, within the depth limit, up to 0.3 below the lowest threshold. |

"Within 50 km" uses the box grown by 50 km in a flat projection centred on the box (x = lon·cos φ₀,
y = lat, 111.195 km per degree), which is accurate to a few percent at regional scale. Distances shown are
great-circle (haversine, R = 6371 km) from the event to the box's nearest point, so they stay right far
from the box too. The tropical-phase
filter applies to the widened box as it does to the box. The 50 km, 10 kt and 0.3 margins are set in
`src/config.py`.

### 6.2 Storm replay

Code: `src/replay.py`. The replay button on a storm in the event table steps through its track against the box.
It is for teaching and never changes a payout, which always comes from the exact clipping in §3.

- The track is sampled every 10 minutes, plus at every fix, with the same linear interpolation in time as §3.
  Moments such as "entered the box" or "reached the trigger" are therefore accurate to about 10 minutes and
  can read up to a knot or two off the exact crossing. The slider and chart show the hourly samples.
- Each sample takes the status of the nearer fix in time; at the exact midpoint of a leg it takes the later
  fix's, as in §3. With the tropical-phase filter on, only eligible samples count as in the box.

### 6.3 Guess first

Code: `src/predict.py`. The learner guesses how often the trigger is hit, then sees the record. A guess is
judged against the 95% interval of λ̂ (§5), not the point estimate, because any rate inside the interval is
consistent with the record. The point guesses (1 in 2, 5, 10, 20, 50 and 100 years) are single rates. The two
end choices are open-ended: "every year or more" stands for any rate of at least one a year, and "rarer than
1 in 100" for any rate below 1 in 100 years. A guess is *inside* when its rate or range overlaps the interval,
*too often* when it lies wholly above it and *too rare* when wholly below. Rates of one a year or more are
written "about N per year" rather than as a return period.

## 7. Validation

Not done yet. The plan is to rebuild one public parametric deal's box and trigger and compare its modelled
expected loss with the historical figure.

## 8. Changelog

- 2026-12-13: Storm replay (§6.2) and Guess first (§6.3) documented; Guess first's end choices are now
  open-ended ranges. Near-miss distances use the eligible track only (§6.1). Rates of one a year or more read
  "about N per year". No change to triggers or statistics.
- 2026-12-09: Near misses (§6.1), shown for teaching; Live tab "Why" column (§4.1). No change to triggers
  or statistics.
- 2026-12-04: Text tightened; no change to any rule. Data sources table fixed; sensitivity years listed for
  every dataset.
- 2026-12-04: Limits on drawn and shared boxes (§3.1); map text escaped.
- 2026-12-04: IBTrACS cyclones with USA-agency winds (§2.2), date-line handling (§3), share links and
  sensitivity chart (§3.1).
- 2026-12-04: ComCat M5+ catalog (§2.3), earthquake trigger and live check (§4).
- 2026-12-04: Streamlit explorer for hurricanes; display rules (§3.1).
- 2026-12-04: Track crossing with exact segment clipping, payout ladders, statistics (§3, §5).
- 2026-12-04: HURDAT2 parser and data build (§2.1).
