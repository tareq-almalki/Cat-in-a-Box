"""Near misses: synthetic tracks and quakes around box(0, 0, 10, 10), plus one real check."""
import pandas as pd
import pytest
from shapely.geometry import box

from src import config
from src import quakes as qk
from src.geometry import crossings, quake_crossings
from src.nearmiss import JUST_BELOW, OUTSIDE, TOO_DEEP, cyclone_near_misses, distance_km, quake_near_misses, widen
from tests.test_geometry import track

SQUARE = box(0, 0, 10, 10)
CAT3 = config.SAFFIR_SIMPSON_KT[3]  # 96 kt


def test_distance_and_widen():
    assert distance_km(SQUARE, 5, 5) == 0
    assert distance_km(SQUARE, 10.5, 5) == pytest.approx(0.5 * 111.195 * 0.99619, rel=1e-3)  # cos 5°
    w = widen(SQUARE, 50)
    assert w.contains(SQUARE) and w.bounds[3] == pytest.approx(10 + 50 / 111.195)


def test_distance_far_away_is_great_circle():
    # Tokyo box (nearest corner 140.9°E 34.8°N) to Hawaii Island: about 6,400 km by great circle.
    tokyo = box(138.8, 34.8, 140.9, 36.3)
    assert 6300 < distance_km(tokyo, -155.5, 19.5) < 6500


def test_distance_across_date_line():
    fiji = box(176.5, -19.5, 181.8, -15.5)
    assert distance_km(fiji, -178.5, -17) == 0  # 181.5°E written as −178.5
    assert distance_km(fiji, 182.3, -17) == pytest.approx(0.5 * 111.195 * 0.956, rel=0.01)


def cyclones(tracks, threshold=CAT3, triggered=()):
    t = pd.concat(tracks, ignore_index=True)
    return cyclone_near_misses(crossings(t, SQUARE), crossings(t, widen(SQUARE, config.NEAR_MISS_KM)), t,
                               triggered, threshold, SQUARE, 1990, 2010)


def test_strong_storm_just_outside_the_box():
    # Cat 4 runs north 0.3° east of the box (about 33 km) and never enters it.
    nm = cyclones([track([(10.3, -5, 120), (10.3, 5, 120), (10.3, 15, 120)], "AL010000", "NEAR")])
    assert list(nm.kind) == [OUTSIDE]
    assert 30 < nm.distance_km[0] < 36
    assert nm.lon[0] == pytest.approx(10.3) and 0 <= nm.lat[0] <= 10
    assert "Cat 4" in nm.detail[0] and "passed 33 km" in nm.detail[0]


def test_far_storm_and_weak_storm_are_not_near_misses():
    far = track([(12, -5, 140), (12, 15, 140)], "AL020000")       # about 220 km away
    weak = track([(-5, 5, 70), (15, 5, 70)], "AL030000")           # 26 kt short
    assert cyclones([far, weak]).empty


def test_just_below_inside():
    nm = cyclones([track([(-5, 5, 90), (5, 5, 90), (15, 5, 90)], "AL040000")])
    assert list(nm.kind) == [JUST_BELOW]
    assert "6 kt short of 96 kt" in nm.detail[0]


def test_triggered_storm_is_excluded():
    t = track([(-5, 5, 110), (15, 5, 110)], "AL050000")
    assert cyclones([t], triggered={"AL050000"}).empty


def test_weak_in_box_but_strong_just_outside_counts_as_outside():
    # Crosses the box at 90 kt up to its east edge, then strengthens to 120 kt 30 km east of it.
    t = track([(5, -5, 90), (5, 5, 90), (10, 5, 90), (10.27, 5, 120), (15, 15, 60)], "AL060000")
    in_box = crossings(t, SQUARE)
    assert in_box.max_wind_in_box.max() < CAT3  # it doesn't pay
    nm = cyclones([t], triggered=set(in_box.storm_id[in_box.max_wind_in_box >= CAT3]))
    assert list(nm.kind) == [OUTSIDE]
    assert nm.distance_km[0] == 0 and "entered the box weaker" in nm.detail[0]


def test_closest_approach_ignores_extratropical_part():
    # Tropical Cat 4 runs north 0.4° east of the box, then turns extratropical and drifts to 0.05° from it.
    # The tropical half of the turning leg ends at its midpoint (10.225, 5), about 25 km from the box.
    t = track([(10.4, -5, 120), (10.4, 2, 120), (10.05, 8, 120, "EX"), (10.05, 15, 100, "EX")], "AL070000")
    nm = cyclones([t])
    assert list(nm.kind) == [OUTSIDE]
    assert nm.distance_km[0] == pytest.approx(0.225 * 111.195 * 0.99619, rel=0.01)
    assert (nm.lon[0], nm.lat[0]) == pytest.approx((10.225, 5))
    t_all = pd.concat([t], ignore_index=True)
    off = cyclone_near_misses(crossings(t_all, SQUARE, tropical_only=False),
                              crossings(t_all, widen(SQUARE, config.NEAR_MISS_KM), tropical_only=False), t_all, (),
                              CAT3, SQUARE, 1990, 2010, tropical_only=False)
    assert off.distance_km[0] == pytest.approx(0.05 * 111.195 * 0.99619, rel=0.01)  # filter off: whole track


def quake(id_, lon, lat, mag, depth=20.0, year=2000):
    return dict(id=id_, time=pd.Timestamp(f"{year}-06-01", tz="UTC"), lon=lon, lat=lat, depth_km=depth, mag=mag,
                mag_type="mww", place=id_, url="")


def test_quake_kinds():
    cat = pd.DataFrame([
        quake("in_trig", 5, 5, 7.2),
        quake("outside", 10.3, 5, 7.5),             # ~33 km east
        quake("far", 13, 5, 8.0),
        quake("deep", 5, 5, 7.4, depth=300),
        quake("just_below", 5, 5, 6.8),
        quake("very_close", 5, 5, 6.96),
        quake("too_small", 5, 5, 6.0),
        quake("old", 10.3, 5, 7.5, year=1950),       # outside the window
    ], columns=qk.QUAKE_COLUMNS)
    nm = quake_near_misses(quake_crossings(cat, widen(SQUARE, config.NEAR_MISS_KM), 100),
                           quake_crossings(cat, SQUARE), {"in_trig"}, 7.0, 100, SQUARE, 1990, 2010)
    assert dict(zip(nm.event_id, nm.kind)) == {"outside": OUTSIDE, "deep": TOO_DEEP, "just_below": JUST_BELOW,
                                                  "very_close": JUST_BELOW}
    detail = nm.set_index("event_id").detail
    assert "0.2 short of M7" in detail["just_below"]
    assert detail["very_close"].startswith("M6.96, 0.04 short")
