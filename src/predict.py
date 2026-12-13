"""Guess first: the learner guesses how often a trigger is hit, then sees how the record compares.

A guess is a return period. It is judged against the 95% confidence interval of λ̂, not the point estimate,
because any rate inside the interval is consistent with the record. The two end buckets are open-ended
("every year or more", "rarer than 1 in 100"), so each is a range of rates, and a guess is inside when its range
overlaps the interval.
"""
from __future__ import annotations

import math

from src.explain import how_often

# Label → (lowest, highest) annual rate the guess stands for. Ordered from most to least frequent.
GUESSES: dict[str, tuple[float, float]] = {
    "Every year or more": (1.0, math.inf),
    "1 in 2 years": (1 / 2, 1 / 2),
    "1 in 5 years": (1 / 5, 1 / 5),
    "1 in 10 years": (1 / 10, 1 / 10),
    "1 in 20 years": (1 / 20, 1 / 20),
    "1 in 50 years": (1 / 50, 1 / 50),
    "1 in 100 years": (1 / 100, 1 / 100),
    "Rarer than 1 in 100": (0.0, 1 / 100),
}

INSIDE, TOO_OFTEN, TOO_RARE = "inside", "too often", "too rare"


def _period(rate: float) -> str:
    return "never in this record" if rate <= 0 else how_often(rate)


def verdict(guess: tuple[float, float], s: dict) -> str:
    """Compare a guessed range of rates with the 95% interval [rate_lo, rate_hi]."""
    guess_lo, guess_hi = guess
    if guess_lo > s["rate_hi"]:
        return TOO_OFTEN
    if guess_hi < s["rate_lo"]:
        return TOO_RARE
    return INSIDE


def feedback(guess_label: str, s: dict) -> tuple[str, str]:
    """(verdict, Markdown) for a guess against summarize()'s output."""
    v = verdict(GUESSES[guess_label], s)
    record = (f"The record says **{_period(s['rate'])}** ({s['n']} triggers in {s['T']} years), and the 95% "
              f"interval runs from {_period(s['rate_hi'])} to {_period(s['rate_lo'])}.")
    if v == INSIDE:
        lo, hi = GUESSES[guess_label]
        fits = "is inside" if lo == hi else "overlaps"
        return v, (f"You guessed **{guess_label.lower()}**. {record} Your guess {fits} that range: the record "
                   "can't tell it apart from the estimate.")
    direction = "more often" if v == TOO_OFTEN else "more rarely"
    hint = ("People often overestimate how often a box is hit: a storm or earthquake has to be strong *and* "
            "inside a small area at the same time." if v == TOO_OFTEN else
            "Small boxes are hit rarely, but a large or very exposed box can be hit surprisingly often.")
    return v, f"You guessed **{guess_label.lower()}**, {direction} than the record supports. {record} {hint}"
