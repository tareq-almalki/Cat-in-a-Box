""""Show the math" text for the Explorer's metrics: each formula with this view's numbers filled in.

Every function takes the dict from stats.summarize() and returns Markdown (with $…$ LaTeX) for st.markdown.
The formulas match stats.py and METHODOLOGY.md §5; tests/test_explain.py checks the arithmetic shown.
"""
from __future__ import annotations


def _frac(num: str | float, den: str | float) -> str:
    return rf"\frac{{{num}}}{{{den}}}"


def _pct(x: float) -> str:
    return f"{x:.1%}"


def _pct_tex(x: float) -> str:
    """A percentage inside $…$: LaTeX needs the % sign escaped."""
    return _pct(x).replace("%", r"\%")


def how_often(rate: float) -> str:
    """A positive annual rate in words: '1 in 10 years', or 'about 2.5 per year' once it is at least one a year
    (a return period under a year, such as '1 in 0 years', reads as nonsense)."""
    if rate >= 1:
        return f"about {rate:.1f} per year"
    years = 1 / rate
    return f"1 in {years:.1f} years" if years < 2 else f"1 in {years:.0f} years"


def return_period(rate: float) -> str:
    """'about 1 in 9.7 years', 'about 2.5 triggers per year', or a note that nothing triggered."""
    if rate <= 0:
        return "no trigger in this window, so no return period can be estimated"
    if rate >= 1:
        return f"about {rate:.1f} triggers per year"
    years = 1 / rate
    return f"about 1 in {years:.1f} years" if years < 20 else f"about 1 in {years:.0f} years"


def triggering_events(s: dict, n_considered: int, noun: str) -> str:
    T, n = s["T"], s["n"]
    return (
        f"**What it counts.** Every event in the window {s['start_year']}–{s['end_year']} that met the trigger. "
        f"{n_considered} {noun}; {n} of them reached the trigger.\n\n"
        f"**The window.** $T$ = {s['end_year']} − {s['start_year']} + 1 = **{T} years**. Years with no event count "
        "too: a quiet year is evidence that the rate is low.\n\n"
        "The rest of this row is built from $n$ and $T$."
    )


def annual_rate(s: dict) -> str:
    n, T, rate = s["n"], s["T"], s["rate"]
    return (
        "**Formula.** The average number of triggers per year:\n\n"
        rf"$$\hat\lambda = {_frac('n', 'T')} = {_frac(n, T)} = {rate:.3f}$$"
        "\n\n"
        f"**In words.** {return_period(rate)[0].upper()}{return_period(rate)[1:]}. A return period is an average gap, not a schedule: "
        "two triggers can come in back-to-back years and then none for decades.\n\n"
        "**Assumption.** Events arrive independently at a steady rate (a Poisson process), so the past "
        f"{T} years stand in for next year."
    )


def confidence_interval(s: dict) -> str:
    n, T, lo, hi = s["n"], s["T"], s["rate_lo"], s["rate_hi"]
    lower = (r"$\lambda_{lo} = 0$ (no events, so the lower bound is zero)" if n == 0 else
             rf"$\lambda_{{lo}} = {_frac(r'\chi^2_{0.025}(2n)', '2T')} = "
             rf"{_frac(rf'\chi^2_{{0.025}}({2 * n})', 2 * T)} = {lo:.3f}$")
    upper = (rf"$\lambda_{{hi}} = {_frac(r'\chi^2_{0.975}(2n+2)', '2T')} = "
             rf"{_frac(rf'\chi^2_{{0.975}}({2 * n + 2})', 2 * T)} = {hi:.3f}$")
    ret = (f"between {how_often(hi)} and {how_often(lo)}" if lo > 0
           else f"rarer than {how_often(hi)}, or it could be far rarer")
    return (
        "**Why a range.** With only "
        f"{n} event{'s' if n != 1 else ''}, chance alone could have given a few more or a few fewer. "
        "The 95% interval is the range of true rates that could plausibly have produced this record.\n\n"
        f"- Lower: {lower}\n- Upper: {upper}\n\n"
        f"So the true rate is plausibly {ret}. "
        "This is the exact (Garwood) Poisson interval. Fewer events or a shorter window make it wider: "
        "try a later start year and watch it grow."
    )


def p_at_least_one(s: dict) -> str:
    rate, p, T = s["rate"], s["p_ge1"], s["T"]
    k = round(s["empirical_freq"] * T)
    return (
        "**Formula.** Under the Poisson model, the chance of zero triggers in a year is $e^{-\\hat\\lambda}$, "
        "so the chance of at least one is\n\n"
        rf"$$P(\geq 1) = 1 - e^{{-\hat\lambda}} = 1 - e^{{-{rate:.3f}}} = {_pct_tex(p)}$$"
        "\n\n"
        f"Its interval, {_pct(s['p_ge1_lo'])}–{_pct(s['p_ge1_hi'])}, comes from putting the ends of the "
        "λ̂ interval into the same formula.\n\n"
        f"**Check against the record.** {k} of the {T} years had at least one trigger: "
        rf"${_frac(k, T)} = {_pct_tex(s['empirical_freq'])}$. "
        "If the two disagree a lot, events may cluster in some years more than the Poisson model expects."
    )


def expected_loss(s: dict) -> str:
    T, el, el_u = s["T"], s["el_empirical"], s["el_poisson"]
    return (
        "**What it means.** The share of the principal an investor would expect to lose in an average year. "
        "It is the number a price starts from.\n\n"
        "**Formula.** Add up each year's payouts, cap each year at 100% (the principal can be lost only once), "
        "then average over every year, empty ones included:\n\n"
        rf"$$EL = {_frac(r'\sum_{years}\min(1,\ \text{payouts that year})', 'T')} = "
        rf"{_frac(f'{el * T:.2f}', T)} = {_pct_tex(el)}$$"
        "\n\n"
        f"With a simple trigger that pays 100%, EL is the share of years with a trigger. With a ladder, "
        f"smaller events pay less, so EL falls.\n\n"
        f"**Without the cap:** total payouts / $T$ = {_pct(el_u)}"
        + (". The same here: no year paid more than 100%." if abs(el_u - el) < 1e-12 else
           ". Higher, because some years had more than one trigger and the cap cut them back.")
    )


def spread(s: dict) -> str:
    el, sp = s["el_empirical"], s["spread"]
    return (
        "**From expected loss to a price.** Investors want more than the expected loss: they are paid for "
        "the uncertainty in the model, for putting capital at risk and for the chance of losing everything in one "
        "year. Catastrophe bonds have often paid a spread of roughly 2–4 times expected loss.\n\n"
        rf"$$2 \times {_pct_tex(el)} = {_pct_tex(sp[2])} \qquad 4 \times {_pct_tex(el)} = {_pct_tex(sp[4])}$$"
        "\n\n"
        "This is a teaching range, not a price. Real pricing uses catastrophe models, market conditions and "
        "the deal's terms."
    )
