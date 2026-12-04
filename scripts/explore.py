"""Command-line trigger explorer (Phase 2 deliverable, no UI).

    python scripts/explore.py                         # Miami, Cat 3+, since 1900
    python scripts/explore.py --preset new_orleans --cat 4 --start 1950
    python scripts/explore.py --ladder 3:25 4:50 5:100
    python scripts/explore.py --all-statuses          # include extratropical phases
"""
import argparse
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config  # noqa: E402
from src.geometry import crossings  # noqa: E402
from src.presets import PRESETS, get_preset  # noqa: E402
from src.stats import sensitivity, summarize  # noqa: E402
from src.triggers import apply_trigger, category_ladder  # noqa: E402

pct = "{:.2%}".format


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="miami",
                    choices=[k for k, p in PRESETS.items() if p.peril == "hurricane"])
    ap.add_argument("--cat", type=int, default=3, help="minimum category for a 100%% payout")
    ap.add_argument("--ladder", nargs="+", metavar="CAT:PCT", help="e.g. 3:25 4:50 5:100")
    ap.add_argument("--start", type=int, default=config.DEFAULT_START_YEAR)
    ap.add_argument("--all-statuses", action="store_true")
    a = ap.parse_args()

    tracks = pd.read_parquet(config.HURDAT_ATL_PARQUET)
    storms = pd.read_parquet(config.HURDAT_ATL_STORMS_PARQUET)
    end = int(tracks["year"].max())
    p = get_preset(a.preset)
    if a.ladder:
        ladder = category_ladder({int(c): float(v) / 100 for c, v in (x.split(":") for x in a.ladder)})
    else:
        ladder = category_ladder({a.cat: 1.0})

    t0 = time.perf_counter()
    cx = crossings(tracks, p.polygon, tropical_only=not a.all_statuses, storms=storms)
    ev_all = apply_trigger(cx, ladder)
    dt = time.perf_counter() - t0
    ev = ev_all[ev_all.year.between(a.start, end)]

    tiers = ", ".join(f"≥{t:.0f} kt → {pct(v)}" for t, v in ladder.tiers)
    print(f"\n{p.name}  {p.bounds}  |  {tiers}  |  {a.start}–{end}")
    print(f"{len(cx)} storms crossed the box (all years); {len(ev)} triggered in window  [{dt:.2f}s]\n")

    if len(ev):
        show = ev.assign(
            date=ev["date"].dt.strftime("%Y-%m-%d %H:%M"),
            intensity=ev["intensity"].round(1),
            mph=(ev["intensity"] * config.KT_TO_MPH).round().astype(int),
            payout=ev["payout"].map(pct),
            L=ev["landfall_in_box"].map({True: "L", False: ""}),
        )[["event_id", "name", "date", "intensity", "mph", "category", "payout", "L"]]
        print(show.rename(columns={"intensity": "kt", "category": "cat"}).to_string(index=False))

    s = summarize(ev_all, a.start, end)
    print(f"""
  T = {s['T']} years, n = {s['n']}
  λ̂ = {s['rate']:.4f}/yr   95% CI [{s['rate_lo']:.4f}, {s['rate_hi']:.4f}]   (1 in {1/s['rate'] if s['rate'] else float('inf'):.1f} yrs)
  P(≥1/yr) = {pct(s['p_ge1'])}  [{pct(s['p_ge1_lo'])}, {pct(s['p_ge1_hi'])}]   empirical {pct(s['empirical_freq'])}
  EL (empirical, capped) = {pct(s['el_empirical'])}   EL (Poisson, uncapped) = {pct(s['el_poisson'])}
  Illustrative spread at 2x–4x EL: {pct(s['spread'][2])} – {pct(s['spread'][4])}  (not a price)
""")
    sens = sensitivity(ev_all, end)
    for c in ("rate", "rate_lo", "rate_hi"):
        sens[c] = sens[c].map("{:.4f}".format)
    for c in ("p_ge1", "empirical_freq", "el_empirical", "el_poisson"):
        sens[c] = sens[c].map(pct)
    print("Sensitivity to start year:")
    print(sens.to_string(index=False))


if __name__ == "__main__":
    main()
