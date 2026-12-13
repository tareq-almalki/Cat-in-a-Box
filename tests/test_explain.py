"""'Show the math' text: the numbers it shows must be the numbers stats.summarize() computed."""
import pandas as pd

from src import explain
from src.stats import summarize


def summary(rows, start=2001, end=2010):
    return summarize(pd.DataFrame(rows, columns=["year", "payout"]), start, end)


THREE_IN_TEN = summary([(2002, 1.0), (2005, 1.0), (2005, 0.5), (2009, 0.25)])  # 4 events in 3 years, 10 years


def test_rate_shows_n_over_T():
    text = explain.annual_rate(THREE_IN_TEN)
    assert r"\frac{4}{10} = 0.400" in text
    assert "about 1 in 2.5 years" in text.lower()


def test_ci_shows_degrees_of_freedom_and_bounds():
    s = THREE_IN_TEN
    text = explain.confidence_interval(s)
    assert r"\chi^2_{0.025}(8)" in text and r"\chi^2_{0.975}(10)" in text and "{20}" in text
    assert f"{s['rate_lo']:.3f}" in text and f"{s['rate_hi']:.3f}" in text


def test_p_ge1_matches_empirical_years():
    text = explain.p_at_least_one(THREE_IN_TEN)
    assert r"e^{-0.400}" in text and r"33.0\%" in text
    assert "3 of the 10 years" in text and r"\frac{3}{10} = 30.0\%" in text


def test_expected_loss_uses_capped_years():
    s = THREE_IN_TEN  # yearly payouts 1, min(1, 1.5) = 1, 0.25 → 2.25 / 10
    text = explain.expected_loss(s)
    assert r"\frac{2.25}{10} = 22.5\%" in text
    assert "27.5%" in text and "cap cut them back" in text  # uncapped: 2.75 / 10


def test_expected_loss_without_capping():
    text = explain.expected_loss(summary([(2003, 1.0)]))
    assert "no year paid more than 100%" in text


def test_spread_multiples():
    text = explain.spread(THREE_IN_TEN)
    assert r"2 \times 22.5\% = 45.0\%" in text and r"4 \times 22.5\% = 90.0\%" in text


def test_zero_events_does_not_divide_by_zero():
    s = summary([])
    for fn in (explain.annual_rate, explain.confidence_interval, explain.p_at_least_one, explain.expected_loss,
               explain.spread):
        assert fn(s)
    assert "no trigger in this window" in explain.annual_rate(s).lower()
    assert r"\lambda_{lo} = 0" in explain.confidence_interval(s)


def test_triggering_events_window():
    text = explain.triggering_events(THREE_IN_TEN, 9, "storms that crossed the box")
    assert "2010 − 2001 + 1 = **10 years**" in text and "9 storms" in text


def test_more_than_one_a_year_reads_per_year():
    s = summary([(y, 1.0) for y in range(2001, 2011) for _ in range(3)])  # 30 events in 10 years
    assert s["rate_lo"] > 1
    assert "about 3.0 triggers per year" in explain.annual_rate(s).lower()
    ci = explain.confidence_interval(s)
    assert "1 in 0 years" not in ci and f"between about {s['rate_hi']:.1f} per year and about" in ci


def test_how_often():
    assert explain.how_often(0.1) == "1 in 10 years"
    assert explain.how_often(0.8) == "1 in 1.2 years"
    assert explain.how_often(2.5) == "about 2.5 per year"
