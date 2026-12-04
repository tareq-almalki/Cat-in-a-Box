"""Phase 2 tests: rates, Poisson CI, expected loss, plus real-data checks
for the full pipeline (crossings → trigger → stats)."""
import math

import pandas as pd
import pytest
from scipy.stats import chi2

from src import config
from src.stats import (
    annual_rate,
    expected_loss_empirical,
    expected_loss_poisson,
    garwood_ci,
    implied_spread,
    p_at_least_one,
    sensitivity,
    summarize,
)


def events(rows):
    return pd.DataFrame(rows, columns=["year", "payout"])


class TestRates:
    def test_annual_rate(self):
        assert annual_rate(5, 10) == 0.5

    def test_garwood_zero_events(self):
        lo, hi = garwood_ci(0, 100)
        assert lo == 0
        assert hi == pytest.approx(-math.log(0.025) / 100)  # 3.689/T

    def test_garwood_matches_scipy_reference(self):
        lo, hi = garwood_ci(5, 10)
        assert lo == pytest.approx(chi2.ppf(0.025, 10) / 2 / 10)
        assert hi == pytest.approx(chi2.ppf(0.975, 12) / 2 / 10)
        # published table values for n = 5: (1.6235, 11.6683) events
        assert lo * 10 == pytest.approx(1.6235, abs=1e-4)
        assert hi * 10 == pytest.approx(11.6683, abs=1e-4)

    def test_p_at_least_one(self):
        assert p_at_least_one(0) == 0
        assert p_at_least_one(0.1) == pytest.approx(1 - math.exp(-0.1))


class TestExpectedLoss:
    def test_annual_cap(self):
        ev = events([(2000, 1.0), (2000, 1.0)])
        assert expected_loss_empirical(ev, 1991, 2000) == pytest.approx(0.1)  # not 0.2
        assert expected_loss_poisson(ev, 1991, 2000) == pytest.approx(0.2)

    def test_partial_payouts_sum_then_cap(self):
        ev = events([(2000, 0.5), (2000, 0.25), (2001, 0.75), (2001, 0.5)])
        # 2000 → 0.75, 2001 → min(1.25, 1) = 1.0 ; T = 10
        assert expected_loss_empirical(ev, 1992, 2001) == pytest.approx(0.175)
        assert expected_loss_poisson(ev, 1992, 2001) == pytest.approx(0.2)

    def test_divides_by_all_years_not_event_years(self):
        ev = events([(1995, 1.0)])
        assert expected_loss_empirical(ev, 1951, 2000) == pytest.approx(1 / 50)

    def test_events_outside_window_ignored(self):
        ev = events([(1940, 1.0), (1995, 0.5)])
        assert expected_loss_empirical(ev, 1951, 2000) == pytest.approx(0.5 / 50)

    def test_no_events(self):
        assert expected_loss_empirical(events([]), 1951, 2000) == 0

    def test_implied_spread(self):
        assert implied_spread(0.02) == {2: 0.04, 3: 0.06, 4: 0.08}


class TestSummarize:
    def test_summary_fields(self):
        ev = events([(1995, 1.0), (1995, 0.5), (1999, 0.5)])
        s = summarize(ev, 1991, 2000)
        assert s["T"] == 10 and s["n"] == 3
        assert s["rate"] == pytest.approx(0.3)
        assert s["empirical_freq"] == pytest.approx(0.2)  # 2 of 10 years
        assert s["el_empirical"] == pytest.approx((1.0 + 0.5) / 10)
        assert s["el_poisson"] == pytest.approx(2.0 / 10)
        assert s["p_ge1"] == pytest.approx(1 - math.exp(-0.3))
        assert s["p_ge1_lo"] < s["p_ge1"] < s["p_ge1_hi"]

    def test_sensitivity_rows(self):
        ev = events([(1860, 1.0), (1960, 1.0), (1990, 1.0)])
        tab = sensitivity(ev, 2000, start_years=(1851, 1950, 1980))
        assert tab["start_year"].tolist() == [1851, 1950, 1980]
        assert tab["n"].tolist() == [3, 2, 1]
        assert tab.loc[2, "rate"] == pytest.approx(1 / 21)


# ---------------------------------------------------------------------------
# Real data: end-to-end
# ---------------------------------------------------------------------------
needs_data = pytest.mark.skipif(
    not config.HURDAT_ATL_PARQUET.exists(), reason="run `python scripts/build_data.py` first"
)


@pytest.fixture(scope="module")
def atl():
    return pd.read_parquet(config.HURDAT_ATL_PARQUET)


@needs_data
@pytest.mark.data
class TestRealPipeline:
    def _events(self, atl, preset_key, cat):
        from src.geometry import crossings
        from src.presets import get_preset
        from src.triggers import apply_trigger, category_ladder

        p = get_preset(preset_key)
        cx = crossings(atl, p.polygon)
        return apply_trigger(cx, category_ladder({cat: 1.0}))

    def test_south_florida_cat3_since_1900_has_andrew(self, atl):
        ev = self._events(atl, "miami", 3)
        ev = ev[ev.year >= 1900]
        assert "AL041992" in set(ev.event_id)
        s = summarize(ev, 1900, int(atl.year.max()))
        assert 0 < s["rate"] < 1

    def test_new_orleans_has_katrina(self, atl):
        ev = self._events(atl, "new_orleans", 3)
        assert "AL122005" in set(ev.event_id)
