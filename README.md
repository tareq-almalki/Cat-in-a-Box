# Cat-in-a-Box: Parametric Trigger Explorer

Draw a box, pick a peril and a trigger rule, and see every historical event that would have paid out,
with annual trigger rate, P(≥1 per year), expected loss and an illustrative spread range.
History-based and transparent — see [METHODOLOGY.md](METHODOLOGY.md). Build plan: [PLAN.md](PLAN.md).

**Status:** Phase 5 complete. Atlantic hurricanes (NOAA HURDAT2), global tropical cyclones (IBTrACS),
earthquakes (USGS ComCat), a live earthquake check, and shareable links.

![Trigger Explorer: Miami-Dade, Cat 3+, since 1900](docs/img/explorer-miami.jpg)

In the app:
- **Trigger Explorer.** Pick Hurricane (Atlantic or global track data) or Earthquake, then a preset box or your
  own (rectangle/polygon tools, top-left of the map). Set the trigger: a minimum category or magnitude (plus a
  maximum depth for earthquakes), or a payout ladder, and a start year. You get the triggering events on the
  map, the event table, λ̂ with its 95% CI, P(≥1/yr), expected loss, an illustrative spread range, payouts by
  year and a start-year sensitivity chart. **Save box** keeps the box and trigger for the Live tab;
  **Share**: the page address carries every setting, including a drawn box.
- **Live Quakes.** USGS's real-time feed, with every event checked against your saved earthquake boxes:
  would it have triggered?
- **Methodology.** Every assumption and formula.

| Global cyclones across the date line (Fiji) | Live earthquakes vs saved boxes |
|---|---|
| ![Fiji, IBTrACS](docs/img/explorer-fiji-ibtracs.jpg) | ![Live Quakes](docs/img/live-quakes.jpg) |

Command-line version of the same analysis:

```bash
python scripts/explore.py --preset miami --cat 3 --start 1900
python scripts/explore.py --ladder 3:25 4:50 5:100
python scripts/show_storm.py AL092022        # one storm's track
```

## Run

```bash
python -m venv .venv && .venv/Scripts/activate      # or source .venv/bin/activate
pip install -r requirements.txt
python scripts/build_data.py        # HURDAT2, USGS M5+ catalog, IBTrACS (~315 MB raw, a few minutes) → data/processed/*.parquet
pytest
streamlit run app.py
```

`build_data.py --latest` uses the newest HURDAT2 revision on the NHC site instead of the pinned one.
Real-data tests skip (rather than fail) until the data build has been run.

## Conventions

- `data/processed/` is committed for deployment, but every file in it is written by
  `scripts/build_data.py`; never edit it by hand. Raw downloads stay out of git; `data/raw/README.md`
  records what was downloaded and when.

- Inside `src/`, coordinates are always `(lon, lat)`; conversion to `(lat, lon)` happens only at the folium
  boundary in `app.py`.
- All data acquisition is in `scripts/build_data.py`; nothing in `data/` is hand-edited.

## Deploying to Streamlit Community Cloud

1. Push this repository to GitHub.
2. The processed data the app reads (`data/processed/*.parquet`, about 12 MB) is committed, so no data
   build is needed on Cloud. To refresh it, run `python scripts/build_data.py` and commit the new files.
3. On https://share.streamlit.io choose the repo, branch and `app.py`, and pick Python 3.13 under
   *Advanced settings*. `requirements.txt` is already pinned.
