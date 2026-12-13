# Cat-in-a-Box: Parametric Trigger Explorer

Draw a box on a map, choose a peril and a trigger, and see every recorded event that would have paid,
with the annual trigger rate, the chance of at least one trigger a year, expected loss and an illustrative
spread. The numbers come from the historical record alone; [METHODOLOGY.md](METHODOLOGY.md) explains every
rule and formula.

Data: Atlantic hurricanes from NOAA HURDAT2, cyclones in other basins from IBTrACS, earthquakes from the
USGS ComCat catalog, and USGS's live earthquake feed.

![Trigger Explorer: Miami-Dade, Cat 3+, since 1900](docs/img/explorer-miami.jpg)

## What the app does

- **Trigger Explorer.** Choose Hurricane (Atlantic or global tracks) or Earthquake, then a preset box or one
  you draw with the tools at the top left of the map. Set a minimum category or magnitude (and a maximum
  depth for earthquakes) or a payout ladder, and a start year. You get the triggering events on the map
  and in a table, the annual rate λ̂ with its 95% interval, P(≥1 per year), expected loss, an
  illustrative spread, payouts by year and a start-year sensitivity chart. **Save box** keeps a box for
  the Live tab. To share a view, copy the page address: it holds every setting, including a drawn box.
  **Show the math** under each number shows its formula with that view's numbers filled in. **Near misses**
  (orange) are events that almost paid: strong enough just outside the box, just below the threshold, or too
  deep. **Replay** in the events table steps through a storm's track and shows when the trigger was reached.
  **Guess first** hides the results until you guess how often the trigger is hit.
- **Learn.** Eight short lessons (parametric insurance, cat-in-a-box triggers, the annual rate, confidence
  intervals, expected loss and ladders, basis risk, earthquake triggers, pricing). Each one opens the Explorer
  already set up for it, with a "try it" prompt and a self-check question. Five design challenges set a goal
  for a real contract and check your design live in the Explorer. A searchable glossary explains the terms.
- **Live Quakes.** USGS's real-time feed, with each earthquake checked against your saved boxes and a
  plain-language reason for each result.
- **Methodology.** The rules and formulas.

| Cyclones across the date line (Fiji) | Live earthquakes against saved boxes |
|---|---|
| ![Fiji, IBTrACS](docs/img/explorer-fiji-ibtracs.jpg) | ![Live Quakes](docs/img/live-quakes.jpg) |

The same analysis runs from the command line:

```bash
python scripts/explore.py --preset miami --cat 3 --start 1900
python scripts/explore.py --ladder 3:25 4:50 5:100
python scripts/show_storm.py AL092022        # one storm's track
```

## Running it

```bash
python -m venv .venv && .venv/Scripts/activate      # or: source .venv/bin/activate
pip install -r requirements.txt
pytest
streamlit run app.py
```

The processed data is in the repository. To rebuild it from the sources (about 315 MB of downloads), run
`python scripts/build_data.py`; add `--latest` to use the newest HURDAT2 revision instead of the pinned one.
Tests that need the data skip until it exists.

## Conventions

- Code in `src/` uses `(lon, lat)`. Only `app.py` converts to folium's `(lat, lon)`.
- Only `scripts/build_data.py` writes to `data/`. The processed files are committed so the app can be
  deployed; raw downloads stay out of git, and `data/raw/README.md` records what was downloaded and when.

## Deploying to Streamlit Community Cloud

On https://share.streamlit.io, choose this repository, the `master` branch and `app.py`, and pick
Python 3.13 under *Advanced settings*. No data build is needed. To refresh the data later, run
`python scripts/build_data.py` and commit the new files.
