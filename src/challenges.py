"""Design challenges: a goal for the trigger, checked live against what the Explorer shows.

Each challenge opens the Explorer with starting `settings` (widget keys, as in lessons.py) and lists criteria.
A criterion is a sentence and a test on a View, the state of the Explorer. Every challenge has a known solution,
recorded in `solution` and checked in tests/test_challenges.py against the real data.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from shapely.geometry import Point

from src.lessons import EARTHQUAKE_BASE, HURRICANE_BASE
from src.triggers import Ladder

HOUSTON_DOWNTOWN = (-95.37, 29.76)  # (lon, lat)


@dataclass(frozen=True)
class View:
    peril: str                    # "Hurricane" | "Earthquake"
    box_name: str                 # preset name or "Custom box"
    poly: object                  # shapely polygon in (lon, lat)
    tiers: tuple                  # ladder (threshold, payout) pairs; kt or magnitude
    start_year: int
    max_depth: float | None
    s: dict                       # stats.summarize()
    n_near: int                   # near misses in the window


@dataclass(frozen=True)
class Challenge:
    key: str
    title: str
    brief: str
    settings: dict
    criteria: tuple[tuple[str, Callable[[View], bool]], ...]
    solution: str                 # one way to meet it, shown on request
    hint: str = ""
    solution_settings: dict = field(default_factory=dict)  # for tests

    def check(self, v: View) -> list[tuple[str, bool]]:
        return [(text, bool(test(v))) for text, test in self.criteria]

    def met(self, v: View) -> bool:
        return all(ok for _, ok in self.check(v))


def _box(name: str) -> tuple[str, Callable[[View], bool]]:
    return f"The box is {name}", lambda v: v.box_name == name


CHALLENGES: list[Challenge] = [
    Challenge(
        "pr_ten", "A 1-in-10-year cover for Puerto Rico",
        "Puerto Rico's government wants a contract that pays about once a decade. Choose the category and the "
        "start year so that the trigger is hit between 1 in 8 and 1 in 12.5 years.",
        {**HURRICANE_BASE, "box_Hurricane": "Puerto Rico"},
        (_box("Puerto Rico"),
         ("Annual rate λ̂ between 0.080 and 0.125", lambda v: 0.08 <= v.s["rate"] <= 0.125)),
        "Lower the minimum category: Category 1 since 1900 gives λ̂ ≈ 0.095.",
        hint="A lower threshold is hit more often.",
        solution_settings={"min_cat": 1},
    ),
    Challenge(
        "miami_ladder", "Cheaper cover for Miami",
        "A full payout for every Category 3 costs too much. Design a ladder that still pays something for every "
        "Category 3 and pays 100% for a Category 5, with an expected loss between 3% and 4%.",
        {**HURRICANE_BASE, "mode_Hurricane": "Ladder"},
        (_box("Miami-Dade / South Florida"),
         ("The lowest tier is Category 3 or below (96 kt)", lambda v: min(t for t, _ in v.tiers) <= 96),
         ("A Category 5 pays 100%", lambda v: Ladder(v.tiers).payout(137) == 1.0),
         ("Expected loss between 3.0% and 4.0%", lambda v: 0.03 <= v.s["el_empirical"] <= 0.04),
         ("Window starts in 1900 or earlier", lambda v: v.start_year <= 1900)),
        "Cut the smaller payouts: 20% for Category 3, 40% for Category 4 and 100% for Category 5 gives about 4.0%.",
        hint="The default ladder (25/50/100) is just above 4%.",
    ),
    Challenge(
        "houston_box", "Fewer near misses for Houston",
        "Houston's Category 2 cover leaves too many storms that just missed. Draw your own box that covers "
        "downtown Houston, triggers at least 8 times since 1900, and has at most 5 near misses.",
        {**HURRICANE_BASE, "box_Hurricane": "Houston / Galveston", "min_cat": 2},
        (("The box covers downtown Houston", lambda v: v.poly.covers(Point(*HOUSTON_DOWNTOWN))),
         ("A Category 2 trigger", lambda v: min(t for t, _ in v.tiers) == 83),
         ("Window starts in 1900", lambda v: v.start_year == 1900),
         ("At least 8 triggering events", lambda v: v.s["n"] >= 8),
         ("At most 5 near misses", lambda v: v.n_near <= 5)),
        "The preset box has 6 near misses. A box from 95.8°W to 94.6°W and 29.0°N to 29.8°N has 9 triggers and "
        "4 near misses: it moves the eastern edge in and drops the land to the north.",
        hint="Use the ▭ tool. Watch which orange near misses sit just outside each edge.",
    ),
    Challenge(
        "tokyo_quake", "Tune Tokyo's earthquake cover",
        "A Tokyo buyer wants a contract with a 4–6% chance of paying in any year, counting earthquakes down to at "
        "least 50 km deep.",
        {**EARTHQUAKE_BASE},
        (_box("Tokyo region"),
         ("Maximum depth is 50 km or more", lambda v: v.max_depth is not None and v.max_depth >= 50),
         ("P(≥1 trigger a year) between 4.0% and 6.0%", lambda v: 0.04 <= v.s["p_ge1"] <= 0.06)),
        "Lower the minimum magnitude to M6.7 with the 100 km depth limit: about 4.7%.",
        hint="Each 0.1 of magnitude matters at this size.",
        solution_settings={"min_mag": 6.7},
    ),
    Challenge(
        "narrow_ci", "Narrow the uncertainty",
        "Investors distrust a rate with a wide confidence interval. Keep the Miami box and change the trigger "
        "so that the upper end of λ̂'s 95% interval is less than 2.5 times the lower end.",
        {**HURRICANE_BASE},
        (_box("Miami-Dade / South Florida"),
         ("Upper CI bound < 2.5 × lower bound",
          lambda v: v.s["rate_lo"] > 0 and v.s["rate_hi"] < 2.5 * v.s["rate_lo"])),
        "More events narrow the interval: Category 1 since 1900 gives 27 events and a ratio of about 2.2.",
        hint="A later start year gives better data but fewer events. What gives more events?",
        solution_settings={"min_cat": 1},
    ),
]

CHALLENGES_BY_KEY = {c.key: c for c in CHALLENGES}
