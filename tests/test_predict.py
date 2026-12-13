"""Guess first: verdicts use the confidence interval."""
import pandas as pd

from src.predict import GUESSES, INSIDE, TOO_OFTEN, TOO_RARE, feedback, verdict
from src.stats import summarize

# 13 events in 126 years, like Miami Cat 3+ since 1900: λ̂ ≈ 0.103, CI ≈ 0.055–0.176.
S = summarize(pd.DataFrame({"year": range(1900, 2025, 10), "payout": 1.0}), 1900, 2025)


def test_summary_fixture():
    assert S["n"] == 13 and S["T"] == 126


def test_verdicts():
    assert verdict(GUESSES["1 in 10 years"], S) == INSIDE
    assert verdict(GUESSES["1 in 2 years"], S) == TOO_OFTEN
    assert verdict(GUESSES["1 in 50 years"], S) == TOO_RARE


def test_feedback_text():
    v, text = feedback("1 in 2 years", S)
    assert v == TOO_OFTEN and "more often than the record supports" in text
    assert "1 in 10 years" in text and "13 triggers in 126 years" in text
    v, text = feedback("1 in 10 years", S)
    assert v == INSIDE and "inside that range" in text


def test_no_events():
    s = summarize(pd.DataFrame({"year": [], "payout": []}), 1900, 2025)
    v, text = feedback("Rarer than 1 in 100", s)
    assert v == INSIDE and "never in this record" in text
    assert feedback("1 in 5 years", s)[0] == TOO_OFTEN


def test_guesses_ordered():
    rates = list(GUESSES.values())
    assert rates == sorted(rates, reverse=True)
