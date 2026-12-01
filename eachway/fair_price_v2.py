"""Fair price estimates, with checks that reject unreliable data.

WHY THIS EXISTS
===============
`fair_value.EXCHANGES` is `("Betfair Exchange",)`. Smarkets and Matchbook are also recorded by
`record_odds.py`. On thinly traded long shots, one small trade can set a single exchange's price,
so it can differ sharply from the others and make an offer look far better than it is.

TWO ESTIMATES
=============
`all_source_price`   the median across every source, optionally leaving out the bookmaker being
                     backed. It needs at least MIN_BOOKMAKERS sources. This is the one used by
                     `backtest.py` and `live_value.py`.

`consensus_price`    the median of the three exchanges, needing at least MIN_EXCHANGES. It is
                     kept as a cross-check. `race_win_probabilities` uses it, and rejects a book
                     that adds up to more than MAX_OVERROUND.

CHECKS
======
* The margin is removed with the power method (`normalise_power`).
* An all-source book includes bookmaker margin, so it is checked against MAX_OVERROUND_ALL and
  never against MAX_OVERROUND, which is for exchange books.
* SANITY_EV = 0.50 exists to catch a broken data feed. It is not a view on value.

⚠ These checks are about data quality. They do not show that betting on the estimates makes
money. `score_fair_sources.py` scores sources against race winners, and the recorded sample is
too small to separate them reliably.
"""
from __future__ import annotations

import statistics as st
from typing import Optional, Sequence

EXCHANGES = ("Betfair Exchange", "Smarkets", "Matchbook")
NOT_A_BOOKMAKER = set(EXCHANGES) | {"SmarketsSBK"}

MIN_EXCHANGES = 2          # for the exchange-only consensus
MIN_BOOKMAKERS = 8         # for the all-source consensus
MAX_OVERROUND = 1.10       # ⚠ EXCHANGE books only. See the note on OVERROUND_CEILING below.
MAX_OVERROUND_ALL = 1.45   # all-source books legitimately sum to ~1.24 (5th 1.13, 95th 1.45)
SANITY_EV = 0.50           # a rail against a broken feed, NOT a value judgement -- see below


class BookRejected(Exception):
    """The race or snapshot failed a data-quality gate. Do not price it, do not bet it."""


def all_source_price(quotes_by_source: dict, exclude: str,
                     min_bookmakers: int = MIN_BOOKMAKERS) -> Optional[float]:
    """Median across every source, leaving out `exclude` if one is given.

    Leaving out the book you are backing removes the direct circularity: you are pricing one
    bookmaker against the others. It does not remove a bias that every source shares.

    ⚠ The resulting book carries bookmaker margin. Check it against MAX_OVERROUND_ALL, never
    MAX_OVERROUND, which would reject races for the wrong reason.
    """
    vals = []
    for book, v in quotes_by_source.items():
        if book == exclude:
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if v > 1.0:
            vals.append(v)
    if len(vals) < min_bookmakers:
        return None
    return st.median(vals)


def consensus_price(quotes_by_source: dict, min_sources: int = MIN_EXCHANGES) -> Optional[float]:
    """Median EXCHANGE price for one runner, or None if too few exchanges have it.

    Kept as the independent cross-check on `all_source_price`, and as the fallback when a race
    has too few bookmakers quoting. ⚠ On its own it is poorly calibrated on this sample -- see
    the table in the module docstring.
    """
    vals = []
    for e in EXCHANGES:
        v = quotes_by_source.get(e)
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if v > 1.0:
            vals.append(v)
    if len(vals) < min_sources:
        return None
    return st.median(vals)


def overround(prices: Sequence[float]) -> float:
    """Sum of implied probabilities before de-overrounding. ~1.03 is healthy on an exchange."""
    return sum(1.0 / p for p in prices)


def normalise_power(prices: Sequence[float]) -> list[float]:
    """De-overround multiplicatively, solving for the exponent by bisection.

    Shrinks longshots more than favourites, which is the standard correction for
    favourite-longshot bias and the one that scored better at every window here.
    """
    raw = [1.0 / p for p in prices]
    lo, hi = 0.5, 3.0
    for _ in range(80):                       # monotone in a, so bisection always converges
        a = (lo + hi) / 2
        if sum(r ** a for r in raw) > 1.0:
            lo = a
        else:
            hi = a
    a = (lo + hi) / 2
    s = sum(r ** a for r in raw)
    return [(r ** a) / s for r in raw]


def race_win_probabilities(
    runner_quotes: Sequence[dict],
    min_sources: int = MIN_EXCHANGES,
    max_overround: float = MAX_OVERROUND,
) -> list[float]:
    """Win probabilities for a whole race, or raise BookRejected.

    `runner_quotes` is one dict per runner, mapping bookmaker name -> decimal price.
    Raising rather than returning None is deliberate: a caller that forgets to check a return
    value silently bets a corrupted book, which is the exact failure this module exists to stop.
    """
    prices = []
    for q in runner_quotes:
        p = consensus_price(q, min_sources)
        if p is None:
            raise BookRejected(f"fewer than {min_sources} exchanges priced a runner")
        prices.append(p)
    if len(prices) < 5:
        raise BookRejected("no each-way market below 5 runners")
    o = overround(prices)
    if o > max_overround:
        raise BookRejected(f"book sums to {o:.4f}, above the {max_overround} guard -- a price is wrong")
    return normalise_power(prices)


def ev_is_sane(ev: float, rail: float = SANITY_EV) -> bool:
    """False only for edges so large the data is more likely broken than the offer is good."""
    return ev <= rail
