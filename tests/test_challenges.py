"""Every challenge fails at its starting settings and is met by its recorded solution, on the real data."""
import pytest
from shapely.geometry import box

from src import config
from src.challenges import CHALLENGES, CHALLENGES_BY_KEY, View
from src.presets import presets_for

pytestmark = [pytest.mark.data,
              pytest.mark.skipif(not (config.HURDAT_ATL_PARQUET.exists() and config.QUAKES_PARQUET.exists()),
                                 reason="run scripts/build_data.py first")]
END = 2025


@pytest.fixture(scope="module")
def data():
    import pandas as pd
    return (pd.read_parquet(config.HURDAT_ATL_PARQUET), pd.read_parquet(config.HURDAT_ATL_STORMS_PARQUET),
            pd.read_parquet(config.QUAKES_PARQUET))


def view(data, settings, tiers=None, poly=None):
    from src.geometry import crossings, quake_crossings
    from src.nearmiss import cyclone_near_misses, quake_near_misses, widen
    from src.stats import summarize
    from src.triggers import apply_quake_trigger, apply_trigger, category_ladder, Ladder
    tracks, storms, quakes = data
    hu = settings["peril"] == "Hurricane"
    key = "box_Hurricane" if hu else "box_Earthquake"
    name = "Custom box" if poly is not None else settings[key]
    poly = poly if poly is not None else next(p for p in presets_for(settings["peril"].lower())
                                              if p.name == settings[key]).polygon
    start = settings["start_Hurricane" if hu else "start_Earthquake"]
    if hu:
        ladder = Ladder(tiers) if tiers else category_ladder({settings["min_cat"]: 1.0})
        cx = crossings(tracks, poly, storms=storms)
        ev = apply_trigger(cx, ladder)
        near = cyclone_near_misses(cx, crossings(tracks, widen(poly, config.NEAR_MISS_KM), storms=storms), tracks,
                                   ev.event_id, min(ladder.thresholds), poly, start, END)
        depth = None
    else:
        ladder = Ladder(tiers) if tiers else Ladder([(settings["min_mag"], 1.0)])
        depth = settings["max_depth"]
        ev = apply_quake_trigger(quake_crossings(quakes, poly, depth), ladder)
        near = quake_near_misses(quake_crossings(quakes, widen(poly, config.NEAR_MISS_KM), depth),
                                 quake_crossings(quakes, poly), ev.event_id, min(ladder.thresholds), depth, poly,
                                 start, END)
    return View(settings["peril"], name, poly, ladder.tiers, start, depth, summarize(ev, start, END), len(near))


SOLUTIONS = {
    "pr_ten": {},
    "miami_ladder": {"tiers": [(96, 0.2), (113, 0.4), (137, 1.0)]},
    "houston_box": {"poly": box(-95.8, 29.0, -94.6, 29.8)},
    "tokyo_quake": {},
    "narrow_ci": {},
}


@pytest.mark.parametrize("ch", CHALLENGES, ids=lambda c: c.key)
def test_start_fails_and_solution_meets(data, ch):
    start_tiers = [(96, 0.25), (113, 0.5), (137, 1.0)] if ch.settings.get("mode_Hurricane") == "Ladder" else None
    assert not ch.met(view(data, ch.settings, tiers=start_tiers)), ch.check(view(data, ch.settings, start_tiers))
    sol = view(data, {**ch.settings, **ch.solution_settings}, **SOLUTIONS[ch.key])
    assert ch.met(sol), ch.check(sol)


def test_keys_unique():
    assert len(CHALLENGES_BY_KEY) == len(CHALLENGES)
