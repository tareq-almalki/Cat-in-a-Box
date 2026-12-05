"""Trigger statistics over a historical window [start_year, end_year].

T = end_year − start_year + 1 (all years, including years with no events).
`events` is any DataFrame with integer `year` and fractional `payout` (0–1).
Formulas are documented in METHODOLOGY.md §5.
"""
from __future__ import annotations

import math

import pandas as pd
from scipy.stats import chi2

from src import config

SPREAD_MULTIPLES = (2, 3, 4)


def _window(events: pd.DataFrame, start_year: int, end_year: int) -> pd.DataFrame:
    if end_year < start_year:
        raise ValueError("end_year < start_year")
    return events[(events["year"] >= start_year) & (events["year"] <= end_year)]


def n_years(start_year: int, end_year: int) -> int:
    return end_year - start_year + 1


def annual_rate(n: int, T: int) -> float:
    """λ̂ = n / T."""
    return n / T


def garwood_ci(n: int, T: int, conf: float = 0.95) -> tuple[float, float]:
    """Exact (Garwood) Poisson CI for the annual rate."""
    a = 1 - conf
    lo = 0.0 if n == 0 else chi2.ppf(a / 2, 2 * n) / 2 / T
    hi = chi2.ppf(1 - a / 2, 2 * n + 2) / 2 / T
    return float(lo), float(hi)


def p_at_least_one(rate: float) -> float:
    """P(≥1 trigger in a year) under Poisson: 1 − exp(−λ)."""
    return 1 - math.exp(-rate)


def annual_payouts(events: pd.DataFrame, start_year: int, end_year: int) -> pd.Series:
    """Payout per year in the window, summed then capped at 1.0, with
    zero-event years included (index = every year in the window)."""
    ev = _window(events, start_year, end_year)
    years = pd.RangeIndex(start_year, end_year + 1, name="year")
    per_year = ev.groupby("year")["payout"].sum().reindex(years, fill_value=0.0)
    return per_year.clip(upper=1.0)


def expected_loss_empirical(events: pd.DataFrame, start_year: int, end_year: int) -> float:
    """Primary EL: mean over all T years of min(1, Σ payouts in that year)."""
    return float(annual_payouts(events, start_year, end_year).mean())


def expected_loss_poisson(events: pd.DataFrame, start_year: int, end_year: int) -> float:
    """Secondary EL: Σ payouts / T, uncapped (≥ the empirical version)."""
    ev = _window(events, start_year, end_year)
    return float(ev["payout"].sum()) / n_years(start_year, end_year)


def implied_spread(el: float, multiples=SPREAD_MULTIPLES) -> dict[int, float]:
    """Illustrative spread = EL × multiple. Not a price."""
    return {m: round(el * m, 12) for m in multiples}


def summarize(events: pd.DataFrame, start_year: int, end_year: int, conf: float = 0.95) -> dict:
    ev = _window(events, start_year, end_year)
    T = n_years(start_year, end_year)
    n = len(ev)
    rate = annual_rate(n, T)
    lo, hi = garwood_ci(n, T, conf)
    el = expected_loss_empirical(events, start_year, end_year)
    return {
        "start_year": start_year, "end_year": end_year, "T": T, "n": n,
        "rate": rate, "rate_lo": lo, "rate_hi": hi,
        "p_ge1": p_at_least_one(rate), "p_ge1_lo": p_at_least_one(lo), "p_ge1_hi": p_at_least_one(hi),
        "empirical_freq": ev["year"].nunique() / T,
        "el_empirical": el,
        "el_poisson": expected_loss_poisson(events, start_year, end_year),
        "spread": implied_spread(el),
    }


def sensitivity(
    events: pd.DataFrame,
    end_year: int,
    start_years=config.SENSITIVITY_START_YEARS,
) -> pd.DataFrame:
    """Summary for several window start years (same end year)."""
    rows = []
    for s in start_years:
        r = summarize(events, s, end_year)
        rows.append({k: r[k] for k in (
            "start_year", "T", "n", "rate", "rate_lo", "rate_hi",
            "p_ge1", "empirical_freq", "el_empirical", "el_poisson",
        )})
    return pd.DataFrame(rows)
