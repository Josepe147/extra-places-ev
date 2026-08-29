"""Fair value per runner, and the EV of each bookmaker's each-way offer against it.

THE CLAIM THIS MODULE EXISTS TO TEST
====================================
Not "promotional terms are priced above fair value" -- that is too strong and is not what the
data shows. Betting every runner each-way at the most places available, over 33,137 bets in
big-field handicaps 2023-2026, returns **-7.91%**. Extra places are worth **+17.43 percentage
points** at constant price and that is still not enough to clear the overround.

The actual claim is narrower and survives: **on a race with enhanced places, a SUBSET of runners
becomes value, and identifying that subset is the edge.** So this module does not ask "is this
race good?", it asks, runner by runner, "is this specific offer priced above its fair value?"
The output is a count of opportunities and the EV of each, which is the quantity that matters.

WHERE FAIR VALUE COMES FROM
===========================
The Betfair Exchange back price sits inside the same `odds[]` array as the bookmakers, keyed to
the same runner at the same snapshot. That is the reference price: an exchange has no margin of
its own beyond commission, so after removing the book's overround it is the best available
estimate of the market's true win probability.

    p_i  = 1 / D_i                         raw implied probability
    q_i  = p_i / sum(p)                    normalised so the book sums to 1

⚠ **Proportional normalisation is a choice, not a fact.** It assumes the overround is spread
evenly in probability terms. It is known to be imperfect -- the favourite-longshot bias means
longshots are typically overpriced relative to favourites, so proportional scaling leaves
longshots with too much probability. That direction matters here, because extra-place value
concentrates in mid-to-long prices. `--normalise power` is provided to test sensitivity, and any
headline number must be shown to survive both.

⚠ **A complete field is required.** Normalising over a partial book inflates every remaining
runner's probability. Races without an exchange price for every runner are excluded, not patched.

FROM WIN PROBABILITIES TO PLACE PROBABILITIES
=============================================
An each-way place leg pays if the horse finishes in the top `k`. Converting win probabilities to
top-k probabilities needs a model of finishing order. The standard choice is Plackett-Luce: draw
the finishing order sequentially, each remaining horse chosen with probability proportional to
its weight, without replacement.

Computing P(top k) exactly means summing over orderings, which is combinatorially large for
k up to 8 and fields up to 30. The Gumbel-max trick makes sampling exact and cheap:

    if  G_i ~ Gumbel(0,1)  i.i.d.,  then  argmax_i ( log w_i + G_i )  ~  Categorical(w)

and more strongly, **sorting** `log w_i + G_i` descending yields a permutation distributed
exactly as Plackett-Luce. So one vectorised sort per simulation gives an unbiased sample of the
whole finishing order, and P(top k) is the fraction of simulations in which a horse lands there.

Proof sketch of the first line, worth being able to reproduce: P(argmax) = P(log w_i + G_i >
log w_j + G_j for all j). Conditioning on G_i and using that Gumbel CDF is exp(-e^{-x}), the
product over j of exp(-e^{-(log w_i + G_i - log w_j)}) integrates to w_i / sum(w).

⚠ **This is the ONLY modelled component in the project.** The realised settlement in
`promo_terms.py` uses no model at all. Keep the distinction explicit: an attack on Plackett-Luce
touches the EV/selection layer and leaves the realised return untouched.

THE EV OF AN EACH-WAY OFFER
===========================
For decimal price D, each-way denominator d, places k, win probability q and top-k probability
P_k, staking one unit each-way (half on each leg):

    EV = 0.5 * (D * q - 1)  +  0.5 * (D_place * P_k - 1),     D_place = (D-1)/d + 1

An "opportunity" is a (runner, bookmaker) pair with EV > threshold. The threshold is a free
parameter and is therefore the thing most likely to be overfitted -- it must be chosen on an
early period and applied unchanged to a later one, never tuned on the full sample.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Optional, Sequence

from .promo_terms import Quote, place_decimal

EXCHANGES = ("Betfair Exchange",)


def exchange_price(odds_entries) -> Optional[float]:
    """The exchange back price for one runner, or None."""
    for e in odds_entries or []:
        if e.get("bookmaker") in EXCHANGES:
            try:
                d = float(e.get("decimal"))
            except (TypeError, ValueError):
                continue
            if d > 1.0:
                return d
    return None


def normalise(prices: Sequence[float], method: str = "proportional") -> list[float]:
    """Overround-free win probabilities from a complete set of decimal prices.

    proportional : q_i = (1/D_i) / sum(1/D)          -- margin spread evenly in probability
    power        : q_i = (1/D_i)^a, a solved so sum = 1 -- margin spread multiplicatively,
                   which shrinks longshots more than favourites and is the standard correction
                   for favourite-longshot bias.
    """
    raw = [1.0 / p for p in prices]
    if method == "proportional":
        s = sum(raw)
        return [r / s for r in raw]
    if method == "power":
        lo, hi = 0.5, 3.0
        for _ in range(80):  # bisection; monotone in a, so this always converges
            a = (lo + hi) / 2
            s = sum(r ** a for r in raw)
            if s > 1.0:
                lo = a
            else:
                hi = a
        a = (lo + hi) / 2
        s = sum(r ** a for r in raw)
        return [(r ** a) / s for r in raw]
    raise ValueError(f"unknown normalisation {method!r}")


def topk_probabilities(
    win_probs: Sequence[float],
    max_k: int,
    n_sims: int = 20000,
    seed: int = 20260807,
) -> list[list[float]]:
    """P(finish in top k) for every runner and every k in 1..max_k, via Gumbel-max sampling.

    Returns `out[i][k-1]` = P(runner i finishes in the top k).

    Two implementations, which must agree: a vectorised numpy path used in production, and the
    pure-Python reference below it. The reference is slow but obviously correct, and the test
    suite checks the fast path against it -- an optimisation that silently changes a
    distribution is exactly the kind of bug this project cannot afford.

    Seeded explicitly -- never the builtin `hash()`, which is salted per process and would make
    results irreproducible between runs.
    """
    n = len(win_probs)
    max_k = min(max_k, n)
    logw = [math.log(max(p, 1e-12)) for p in win_probs]

    try:
        import numpy as np
    except ImportError:
        return _topk_reference(logw, n, max_k, n_sims, seed)

    rng = np.random.default_rng(seed)
    logw_a = np.asarray(logw)
    counts = np.zeros((n, max_k), dtype=np.int64)
    # Chunked so memory stays bounded for large fields and high simulation counts.
    remaining = n_sims
    chunk = max(1, min(remaining, 20000 * 20 // max(n, 1)))
    while remaining > 0:
        m = min(chunk, remaining)
        remaining -= m
        # Gumbel(0,1) added to log-weights; argsort descending gives an exact PL ordering.
        g = rng.gumbel(size=(m, n))
        order = np.argsort(-(logw_a + g), axis=1)[:, :max_k]
        for k in range(max_k):
            # runners appearing anywhere in the first k+1 ranks
            idx, cnt = np.unique(order[:, : k + 1], return_counts=True)
            counts[idx, k] += cnt
    return (counts / n_sims).tolist()


def _topk_reference(logw, n, max_k, n_sims, seed) -> list[list[float]]:
    """Pure-Python Plackett-Luce sampler. Slow, obviously correct, used to test the fast path."""
    counts = [[0] * max_k for _ in range(n)]
    rng = random.Random(seed)
    for _ in range(n_sims):
        keys = [(logw[i] - math.log(-math.log(rng.random())), i) for i in range(n)]
        keys.sort(reverse=True)
        for rank, (_, i) in enumerate(keys[:max_k]):
            for k in range(rank, max_k):
                counts[i][k] += 1
    return [[c / n_sims for c in row] for row in counts]


@dataclass
class Opportunity:
    """One (runner, bookmaker) offer judged against fair value."""
    horse_id: str
    bookmaker: str
    decimal: float
    places: int
    denom: float
    win_prob: float
    place_prob: float
    ev: float
    is_promotional: bool

    @property
    def ev_pct(self) -> float:
        return 100.0 * self.ev


def offer_ev(quote: Quote, win_prob: float, place_prob: float) -> float:
    """EV of a one-unit each-way bet: 0.5 on the win leg, 0.5 on the place leg."""
    win_leg = quote.decimal * win_prob - 1.0
    place_leg = place_decimal(quote.decimal, quote.denom) * place_prob - 1.0
    return 0.5 * win_leg + 0.5 * place_leg


def race_opportunities(
    horse_ids: Sequence[str],
    quotes_by_runner: Sequence[list[Quote]],
    win_probs: Sequence[float],
    topk: Sequence[Sequence[float]],
    threshold: float = 0.0,
) -> list[Opportunity]:
    """Every offer in a race whose EV clears the threshold.

    Note this evaluates EVERY bookmaker's offer on every runner, not just the best one. A book
    on 6 places at a short price and a book on 5 places at a long price are different offers and
    only one may be value. Collapsing to "the best terms" before computing EV would discard
    exactly the distinction the strategy trades on.
    """
    out: list[Opportunity] = []
    for i, hid in enumerate(horse_ids):
        q_win = win_probs[i]
        for q in quotes_by_runner[i]:
            k = min(q.places, len(topk[i]))
            if k < 1:
                continue
            p_place = topk[i][k - 1]
            ev = offer_ev(q, q_win, p_place)
            if ev > threshold:
                out.append(Opportunity(
                    horse_id=hid, bookmaker=q.bookmaker, decimal=q.decimal,
                    places=q.places, denom=q.denom, win_prob=q_win,
                    place_prob=p_place, ev=ev, is_promotional=q.is_promotional,
                ))
    return out
