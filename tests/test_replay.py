"""Storm replay: sampling and key moments on synthetic tracks around box(0, 0, 10, 10)."""
import pandas as pd
import pytest
from shapely.geometry import box

from src.replay import describe, moments, sample
from tests.test_geometry import track

SQUARE = box(0, 0, 10, 10)


def labels(ms):
    return [m.label for m in ms]


def test_sampling_and_box_flags():
    s = sample(track([(-5, 5, 80), (5, 5, 100), (15, 5, 120)]), SQUARE)
    assert len(s) == 12 * 6 + 1  # 12 hours at 10 minutes, both ends included
    assert s.in_box.any() and not s.in_box.iloc[0] and not s.in_box.iloc[-1]
    assert s.wind_kt.iloc[36] == pytest.approx(100)


def test_moments_in_time_order_with_trigger():
    # Enters at 90 kt, crosses 96 kt inside, leaves stronger still; lifetime peak after the box.
    ms = moments(sample(track([(-5, 5, 80), (5, 5, 100), (15, 5, 120)]), SQUARE), 96)
    assert labels(ms)[:3] == ["First record", "Entered the box", "Reached the trigger (96 kt) in the box"]
    assert set(labels(ms)[3:]) == {"Strongest wind in the box", "Left the box", "Lifetime peak"}
    times = [m.time for m in ms]
    assert times == sorted(times)
    trig = next(m for m in ms if m.label.startswith("Reached"))
    assert 96 <= trig.wind_kt < 98  # accurate to one 10-minute step
    strongest = next(m for m in ms if m.label == "Strongest wind in the box")
    assert strongest.wind_kt == pytest.approx(110, abs=1)  # at the exit edge, lon 10


def test_no_trigger_moment_when_too_weak():
    ms = moments(sample(track([(-5, 5, 70), (15, 5, 70)]), SQUARE), 96)
    assert not any(m.label.startswith("Reached") for m in ms)
    assert "Entered the box" in labels(ms)


def test_extratropical_part_is_not_in_the_box_story():
    ms = moments(sample(track([(-5, 5, 120, "EX"), (5, 5, 120, "EX"), (15, 5, 120, "EX")]), SQUARE), 96)
    assert labels(ms) == ["First record", "Lifetime peak"]


def test_describe():
    assert describe(100) == "100 kt (115 mph), Category 3"
    assert describe(40) == "40 kt (46 mph), tropical storm"
    assert describe(float("nan")) == "wind unknown"


def test_status_at_leg_midpoint_matches_geometry():
    # HU then EX 6 hours later: geometry.py gives the midpoint (3 h) to the later fix, so it is not eligible.
    s = sample(track([(-5, 5, 100), (15, 5, 100, "EX")]), SQUARE)
    mid = s.set_index(s.time - s.time.iloc[0]).loc[pd.Timedelta(hours=3)]
    assert mid.status == "EX" and not mid.eligible
    before = s.set_index(s.time - s.time.iloc[0]).loc[pd.Timedelta(hours=2, minutes=50)]
    assert before.status == "HU" and before.eligible
