"""Guess first: the learner guesses how often a trigger is hit, then sees how the record compares.

A guess is a return period. It is judged against the 95% confidence interval of λ̂, not the point estimate,
because any rate inside the interval is consistent with the record.
"""
from __future__ import annotations

# Label → annual rate. Ordered from most to least frequent.
GUESSES: dict[str, float] = {
    "Every year or more": 1.0,
    "1 in 2 years": 1 / 2,
    "1 in 5 years": 1 / 5,
    "1 in 10 years": 1 / 10,
    "1 in 20 years": 1 / 20,
    "1 in 50 years": 1 / 50,
    "1 in 100 years": 1 / 100,
    "Rarer than 1 in 100": 1 / 300,
}

INSIDE, TOO_OFTEN, TOO_RARE = "inside", "too often", "too rare"


def _period(rate: float) -> str:
    if rate <= 0:
        return "never in this record"
    years = 1 / rate
    return "about every year" if years < 1.5 else f"1 in {years:.0f} years"


def verdict(guess_rate: float, s: dict) -> str:
    lo, hi = s["rate_lo"], s["rate_hi"]
    if guess_rate > hi:
        return TOO_OFTEN
    if guess_rate < lo:
        return TOO_RARE
    return INSIDE


def feedback(guess_label: str, s: dict) -> tuple[str, str]:
    """(verdict, Markdown) for a guess against summarize()'s output."""
    rate = GUESSES[guess_label]
    v = verdict(rate, s)
    record = (f"The record says **{_period(s['rate'])}** ({s['n']} triggers in {s['T']} years), and the 95% "
              f"interval runs from {_period(s['rate_hi'])} to {_period(s['rate_lo'])}.")
    if v == INSIDE:
        return v, (f"You guessed **{guess_label.lower()}**. {record} Your guess is inside that range: the record "
                   "can't tell it apart from the estimate.")
    direction = "more often" if v == TOO_OFTEN else "more rarely"
    hint = ("People often overestimate how often a box is hit: a storm or earthquake has to be strong *and* "
            "inside a small area at the same time." if v == TOO_OFTEN else
            "Small boxes are hit rarely, but a large or very exposed box can be hit surprisingly often.")
    return v, f"You guessed **{guess_label.lower()}**, {direction} than the record supports. {record} {hint}"
