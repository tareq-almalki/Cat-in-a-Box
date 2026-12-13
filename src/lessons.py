"""Learn tab: short lessons, each of which opens the Trigger Explorer already set up.

`settings` maps Explorer widget keys (the same keys that appear in shared links) to values. The app writes them
into session state from a button callback, so no number in a lesson's text is hard-coded: the learner reads the
numbers off the Explorer. tests/test_lessons.py checks every key and value against the app's options.
"""
from __future__ import annotations

from dataclasses import dataclass, field

HURRICANE_BASE = {
    "peril": "Hurricane", "hu_data": "Atlantic (HURDAT2)", "box_Hurricane": "Miami-Dade / South Florida",
    "mode_Hurricane": "Simple (100%)", "min_cat": 3, "start_Hurricane": 1900, "tropical_only": True,
    "show_below": True, "show_near": True, "guess_first": False,
}
EARTHQUAKE_BASE = {
    "peril": "Earthquake", "box_Earthquake": "Tokyo region", "mode_Earthquake": "Simple (100%)", "min_mag": 7.0,
    "max_depth": 100, "start_Earthquake": 1900, "show_below": True, "show_near": True,
    "guess_first": False,
}


@dataclass(frozen=True)
class Lesson:
    key: str
    title: str
    icon: str                 # Material Symbols name
    summary: str              # one line, shown in the lesson list
    body: str                 # Markdown
    try_it: str               # what to do once the Explorer opens
    question: str
    answer: str
    settings: dict = field(default_factory=dict)


def _hu(**overrides) -> dict:
    return {**HURRICANE_BASE, **overrides}


def _eq(**overrides) -> dict:
    return {**EARTHQUAKE_BASE, **overrides}


LESSONS: list[Lesson] = [
    Lesson(
        "parametric", "What parametric insurance is", "bolt",
        "Insurance that pays when a measured event happens, not after the damage is assessed.",
        "Ordinary (indemnity) insurance pays for the loss you can prove: adjusters visit, claims are filed, and "
        "payment can take months. **Parametric** insurance agrees in advance on a measurable event and a payout. "
        "If the event happens, it pays, usually within days or weeks: an independent calculation agent first "
        "reports what was measured, and the payout follows from that.\n\n"
        "Governments, utilities and aid agencies use it when fast cash matters more than an exact match to the "
        "damage: to pay for emergency response, keep services running or repair roads. Investors take on the "
        "risk through **catastrophe bonds**: they lose some or all of their principal if the trigger is hit, and "
        "are paid a spread for taking the risk.",
        "Look at the map. Each coloured track is a hurricane that would have paid this contract. Hover over one "
        "to see its wind speed in the box.",
        "Why can a parametric contract pay out within weeks when an indemnity policy often takes months?",
        "Nobody has to assess the damage. The trigger uses a published measurement (a storm's wind speed or an "
        "earthquake's magnitude), so once that is known, the payout is known.",
        _hu(),
    ),
    Lesson(
        "cat_in_box", "The cat-in-a-box trigger", "crop_square",
        "A box on the map plus a strength threshold: the simplest parametric trigger.",
        "A **cat-in-a-box** trigger has two parts:\n\n"
        "1. **The box**: an area drawn around what is being protected, such as a city.\n"
        "2. **The threshold**: how strong the event must be *inside the box*. For hurricanes this is a "
        "Saffir-Simpson category, measured by the strongest wind recorded while the storm is in the box.\n\n"
        "A storm that was a Category 5 at sea but weakened to a Category 2 before reaching the box does not "
        "trigger a Category 3 contract. Only the part of the track inside the box counts.",
        "Change the box from Miami to Tampa Bay, then to Houston. Watch how the number of triggering events "
        "changes with the same Category 3 threshold.",
        "A storm passes through the box as a Category 2 and strengthens to Category 4 after it leaves. Does a "
        "Category 3 contract pay?",
        "No. Only the wind recorded inside the box counts, and inside the box it was a Category 2.",
        _hu(),
    ),
    Lesson(
        "frequency", "How often: the annual rate λ̂", "event_repeat",
        "Count the triggers, divide by the years, and turn that into a return period.",
        "The simplest estimate of how often a trigger is hit is the number of triggering events $n$ divided by "
        "the number of years watched $T$:\n\n"
        r"$$\hat\lambda = \frac{n}{T}$$"
        "\n\n"
        "If $\\hat\\lambda = 0.1$, the trigger is hit about once every 10 years on average. That "
        "**return period** (1 / λ̂) is an average gap, not a timetable. Under the Poisson model, the chance of "
        "at least one trigger in a given year is $1 - e^{-\\hat\\lambda}$.\n\n"
        "Click **Show the math** under any number in the Explorer to see the formula with that box's numbers.",
        "**Guess first** is on: pick how often you think Miami is hit by a Category 3 or stronger, then press "
        "Reveal. Then move the category slider to 5 and guess again. How much rarer is the trigger?",
        "A trigger has λ̂ = 0.05. Roughly how often does it pay, and what is the chance it pays next year?",
        "About once every 20 years. The chance of at least one trigger next year is 1 − e^(−0.05), about 4.9%.",
        _hu(guess_first=True),
    ),
    Lesson(
        "uncertainty", "How sure: confidence intervals and the start year", "error",
        "A short record gives a wide range. Choosing the start year is a judgement call.",
        "A record of a few dozen years holds only a handful of rare events, so the estimate of λ̂ is uncertain. "
        "The **95% confidence interval** shows the range of true rates that could plausibly have produced "
        "the record.\n\n"
        "Starting earlier gives more years and a narrower interval, but older records are less reliable: before "
        "satellites (about 1966), storms that stayed at sea could go unrecorded and wind speeds were rougher "
        "estimates. Starting later uses better data but fewer years. There is no correct answer; the "
        "**sensitivity to start year** chart shows how much it matters for this box.",
        "This view starts in 1966. Look at the interval under the annual rate, then drag the start year to 1900 "
        "and to 2000 and compare. Scroll down to the sensitivity chart.",
        "Why does a later start year make the confidence interval wider?",
        "Fewer years usually means fewer events. With fewer events, chance has a bigger effect on the count, so "
        "the range of plausible rates is wider.",
        _hu(start_Hurricane=1966),
    ),
    Lesson(
        "expected_loss", "Expected loss and payout ladders", "stairs",
        "What an investor expects to lose in an average year, and how a ladder changes it.",
        "**Expected loss (EL)** is the average share of the principal paid out per year. Each year's payouts are "
        "added up, capped at 100% because the principal can only be lost once, and averaged over every year, "
        "including years with no event.\n\n"
        "A simple trigger pays 100% or nothing. A **payout ladder** pays part of the principal for a smaller "
        "event and more for a bigger one, such as 25% for a Category 3, 50% for a Category 4 and 100% for a "
        "Category 5. Ladders cover moderate events and cost less, because most triggering events pay only part.",
        "This view uses a ladder. Compare its expected loss with the simple trigger (switch **Payout** back to "
        "Simple). Then edit the ladder's payouts and watch the payout-by-year chart.",
        "Two Category 3 storms hit the box in the same year under a simple 100% trigger. What is that year's "
        "payout?",
        "100%. Payouts in a year are capped at the principal: it can only be lost once.",
        _hu(mode_Hurricane="Ladder"),
    ),
    Lesson(
        "basis_risk", "Basis risk: when the trigger and the damage disagree", "call_split",
        "The biggest weakness of parametric cover, and how box design trades it off.",
        "A parametric contract pays on the measurement, not on the damage. **Basis risk** is the gap "
        "between the two:\n\n"
        "- A storm can do heavy damage and **not pay**: its strongest winds missed the box, it was just below "
        "the threshold, or the damage came from flooding rather than wind.\n"
        "- A storm can **pay** with little damage, for example by clipping an empty corner of the box.\n\n"
        "A bigger box catches more damaging storms but also more harmless ones. A higher threshold avoids small "
        "payouts but risks missing a damaging storm that fell just short.",
        "The orange markers and dashed tracks are near misses: storms that were strong enough just outside the "
        "box, or crossed it just below the threshold. Scroll to the **Near misses** table. Then draw your own box "
        "around Miami with the ▭ tool and see which storms you gain or lose.",
        "A Category 2 hurricane stalls over the city and causes severe flooding. A Category 3 box contract "
        "doesn't pay. Is this a flaw in the contract?",
        "It is basis risk, the trade-off the buyer accepted for fast, certain payment. A contract can reduce it "
        "(a lower threshold, a ladder, a rainfall trigger), but each change costs more or brings other gaps.",
        _hu(),
    ),
    Lesson(
        "earthquakes", "Earthquake triggers: magnitude and depth", "earthquake",
        "The same idea for earthquakes, where depth matters as much as size.",
        "Earthquake triggers use the epicentre's location and the **magnitude**. Each step of 1 in magnitude "
        "releases about 32 times more energy, so M8 is far larger than M7.\n\n"
        "**Depth** matters too: a deep earthquake shakes the surface much less than a shallow one of the same "
        "magnitude. Many contracts only count earthquakes shallower than a set depth.",
        "Drag **Maximum depth** from 100 km to 700 km (no limit) and see which events are added. Then raise the "
        "minimum magnitude to 7.5.",
        "An M7.2 earthquake happens 400 km under the box. A contract counts quakes of M7.0 or more within "
        "100 km of the surface. Does it pay?",
        "No. It is strong enough but too deep, and at that depth the shaking at the surface is usually much "
        "weaker.",
        _eq(),
    ),
    Lesson(
        "pricing", "From expected loss to a price", "sell",
        "Why investors ask for more than the expected loss.",
        "If the expected loss is 2% a year, an investor paid only 2% would on average break even while risking "
        "their whole principal. They ask for more to cover:\n\n"
        "- **Model uncertainty**: the confidence interval you saw earlier.\n"
        "- **Tail risk**: losing everything in a single year.\n"
        "- **Capital at risk**: the money is committed to this one risk for years and can't back other risks. "
        "It isn't idle: it is held as collateral and earns a money-market rate, and the spread comes on top.\n\n"
        "Catastrophe bond spreads have often been about 2–4 times the expected loss, which is the range shown in "
        "the Explorer. It is for teaching, not a price.",
        "Compare the illustrative spread for Miami at Category 3 and Category 5. Then try a preset in another "
        "region.",
        "Two bonds have the same expected loss, but one rests on 20 years of data and the other on 120. Which "
        "should pay the higher spread?",
        "Usually the one with 20 years: its rate is far more uncertain, so investors want more for the "
        "model risk.",
        _hu(),
    ),
]

LESSONS_BY_KEY = {lesson.key: lesson for lesson in LESSONS}
