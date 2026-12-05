"""Phase 2 tests: trigger rules and payout ladder."""
import numpy as np
import pandas as pd
import pytest

from src.triggers import (
    Ladder,
    apply_trigger,
    category_from_wind,
    category_ladder,
    simple_ladder,
)


class TestCategory:
    @pytest.mark.parametrize("kt,cat", [
        (30, 0), (63, 0), (64, 1), (82, 1), (83, 2), (95, 2),
        (96, 3), (112, 3), (113, 4), (136, 4), (137, 5), (160, 5),
    ])
    def test_boundaries(self, kt, cat):
        assert category_from_wind(kt) == cat

    def test_nan(self):
        assert category_from_wind(np.nan) is None


class TestLadder:
    def test_highest_tier_met(self):
        lad = Ladder([(96, 0.25), (113, 0.5), (137, 1.0)])
        assert lad.payout(90) == 0
        assert lad.payout(96) == 0.25
        assert lad.payout(120) == 0.5
        assert lad.payout(150) == 1.0

    def test_unsorted_input_is_sorted(self):
        lad = Ladder([(137, 1.0), (96, 0.25), (113, 0.5)])
        assert lad.thresholds == (96, 113, 137)
        assert lad.payout(120) == 0.5

    def test_simple_trigger(self):
        lad = simple_ladder(96)
        assert lad.payout(95.9) == 0
        assert lad.payout(96) == 1.0

    def test_category_ladder_converts_to_knots(self):
        lad = category_ladder({3: 0.25, 4: 0.5, 5: 1.0})
        assert lad.thresholds == (96, 113, 137)
        assert lad.payout(113) == 0.5

    def test_nan_intensity_pays_nothing(self):
        assert simple_ladder(96).payout(np.nan) == 0

    @pytest.mark.parametrize("tiers", [[], [(96, 1.5)], [(96, 0)], [(96, 0.5), (96, 1.0)]])
    def test_invalid(self, tiers):
        with pytest.raises(ValueError):
            Ladder(tiers)


class TestApplyTrigger:
    def test_returns_triggering_events_only(self):
        cx = pd.DataFrame({
            "storm_id": ["A", "B", "C"],
            "name": ["X", "Y", "Z"],
            "year": [2000, 2001, 2001],
            "max_wind_time": pd.to_datetime(["2000-09-01", "2001-08-01", "2001-09-01"], utc=True),
            "max_wind_in_box": [120.0, 80.0, 140.0],
            "landfall_in_box": [True, False, False],
        })
        ev = apply_trigger(cx, category_ladder({3: 0.25, 4: 0.5, 5: 1.0}))
        assert ev["event_id"].tolist() == ["A", "C"]
        assert ev["payout"].tolist() == [0.5, 1.0]
        assert ev["category"].tolist() == [4, 5]
        assert ev["intensity"].tolist() == [120.0, 140.0]
        assert {"event_id", "name", "date", "year", "intensity", "category", "payout"} <= set(ev.columns)

    def test_empty(self):
        cx = pd.DataFrame(columns=["storm_id", "name", "year", "max_wind_time", "max_wind_in_box", "landfall_in_box"])
        ev = apply_trigger(cx, simple_ladder(96))
        assert len(ev) == 0 and "payout" in ev.columns


def test_highest_tier_reached_wins_even_if_payouts_are_not_increasing():
    lad = Ladder([(96, 0.5), (113, 0.25)])
    assert lad.payout(120) == 0.25
