"""Glossary for the Learn tab: plain-language definitions, alphabetical."""
from __future__ import annotations

GLOSSARY: dict[str, str] = {
    "Annual rate (λ̂)": "The average number of triggering events per year in the record: events ÷ years.",
    "Attachment and exhaustion": "In a ladder, the lowest tier where payments start (attachment) and the tier "
                                 "that pays the full principal (exhaustion).",
    "Basis risk": "The gap between what a parametric contract pays and the loss actually suffered. A damaging "
                  "event can pay nothing, and a harmless one can pay in full.",
    "Best track": "The official record of a cyclone's centre position and strength, usually every 6 hours, "
                  "revised after the season. HURDAT2 and IBTrACS are best-track datasets.",
    "Box": "The area a cat-in-a-box trigger watches. Only what happens inside it counts.",
    "Cat-in-a-box": "A parametric trigger that pays when a catastrophe of a set strength happens inside a "
                    "set area.",
    "Catastrophe bond": "A bond whose investors lose some or all of their principal if a defined catastrophe "
                        "happens. In exchange they earn a spread over a safe interest rate.",
    "Confidence interval": "The range of true values that could plausibly have produced the observed record. "
                           "The app shows 95% intervals.",
    "Depth": "How far below the surface an earthquake starts (the hypocentre). Deeper earthquakes shake the "
             "surface less.",
    "Epicentre": "The point on the surface directly above where an earthquake starts.",
    "Expected loss (EL)": "The average share of the principal paid out per year, counting every year, "
                          "including quiet ones. Each year is capped at 100%.",
    "Extratropical": "A cyclone that has lost its tropical structure, often after moving over cold water. "
                     "The app ignores these phases by default.",
    "Indemnity insurance": "Insurance that pays for the loss you can show, after it is assessed.",
    "Knot (kt)": "One nautical mile per hour, about 1.15 mph or 1.85 km/h. Cyclone winds are recorded in knots.",
    "Magnitude": "A measure of an earthquake's size. Each step of 1 releases about 32 times more energy.",
    "Near miss": "In this app, an event that came close to triggering: strong enough just outside the box, "
                 "just below the threshold, or (earthquakes) too deep.",
    "Parametric insurance": "Insurance that pays an agreed amount when a measured event happens, without "
                            "assessing the damage.",
    "Payout ladder": "A set of tiers that pays more for stronger events, such as 25% for Category 3 and 100% "
                     "for Category 5.",
    "Poisson process": "A model where events happen independently at a steady average rate. It turns the "
                       "annual rate into the chance of at least one event a year.",
    "Principal": "The money investors put into a catastrophe bond, and what a payout takes from them.",
    "Return period": "The average gap between events, 1 ÷ annual rate. A 1-in-10-year event can happen in "
                     "two years running.",
    "Saffir-Simpson category": "A hurricane scale from 1 to 5 by 1-minute sustained wind: 64, 83, 96, 113 "
                               "and 137 kt.",
    "Satellite era": "Roughly from 1966, when satellites began watching every storm. Earlier records miss "
                     "storms that stayed at sea.",
    "Spread": "What investors earn for taking catastrophe risk, as a yearly share of principal. It is usually "
              "a multiple of expected loss.",
    "Trigger": "The rule that decides whether a parametric contract pays.",
}
