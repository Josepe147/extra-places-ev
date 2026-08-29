"""Fair price from the exchange consensus, with the corruption guards that 21 Aug 2026 justified.

WHY THIS EXISTS
===============
`fair_value.EXCHANGES` is `("Betfair Exchange",)`. Smarkets and Matchbook are recorded at every
poll by `record_odds.py` and were never read. On 20-21 Aug the live data showed what that costs:
half of Strategy 1's qualifying offers existed only because Betfair's last traded price disagreed
with both peers, on illiquid longshots where a single small trade sets the price. Median bet price
under the old code was 81.0 decimal; under this module it is 5.2.

⚠ THE JUSTIFICATION IS ROBUSTNESS, NOT ACCURACY. Scored on log loss against 107 settled races,
Betfair ALONE is marginally BETTER than the median of three (1.8881 vs 1.8926 at T-15min). Every
source lands in 1.877-1.913 and nothing separates them. A corrupted price on a 100/1 shot barely
moves the winner's probability, so an accuracy test cannot see it -- but it destroys the EV on that
runner, which is the only number the strategy acts on. Do not defend this module by claiming it
predicts better. It does not. It fails less badly.

THE RULE, and the evidence for each step
========================================
1. GATE       require a complete book from >= 2 of the 3 exchanges, else skip the race.
              Of 102 completely-priced races, 12 had Betfair alone -- and ALL TWELVE failed the
              overround check below. Thin markets are thin everywhere, so missing peer coverage
              is itself the alarm and no Betfair-only fallback is worth having. Costs 12% of races.
2. PRICE      fair price per runner = median of the available exchange prices.
3. NORMALISE  power, not proportional. Won at every window for every source, 40 of 40 comparisons.
              The effect is small (0.001-0.005 nats) but perfectly consistent, and it was measured
              on outcomes rather than on strategy profit, so it cannot have been fitted.
4. GUARD      reject the snapshot if the priced book sums above 1.10. A Betfair back book should
              sum to about 1.03. Measured over 270 race-snapshots where all three had a complete
              book, by Betfair's own overround:

                  overround      n     median worst runner (peer/Betfair)   some runner >2x off
                  <= 1.05      197                    1.10x                         6%
                  1.05-1.15     64                    1.70x                        34%
                  1.15-1.40      6                    5.32x                       100%
                  > 1.40         3                   16.45x                       100%

              Above 1.15 it is CERTAIN that some runner is at least twice away from its peers.
              This is the most useful finding in the set because it needs no second exchange --
              a book that does not sum properly is a broken book, and you can check it for free
              before you bet.
5. RAIL       ⚠ REVISED 21 Aug. There was a hard EV cap at +20% here. Joseph objected that it
              discards real value rather than fixing the estimate that produced it, and testing
              proved him right twice over.

              First, the cap NEVER BINDS: under the exchange consensus the highest EV the strategy
              ever saw was +17.3%, so rows with and without the cap are identical to the bet. It
              was a rule with no evidence behind it.

              Second, and more important, the cap was treating a symptom. A better fair price
              prices the same offers out ON THEIR OWN. Using every source rather than the three
              exchanges, the calibration gap between predicted and realised collapses:

                  fair price              predicted   realised    gap        bets  races
                  exchange median (3)       +13.3%    +132.8%   +119.5pp      18     6
                  ALL sources (~33)         +11.9%     +16.9%     +5.0pp      21     7
                  bookmakers only           +12.1%     +63.7%    +51.6pp      20     6
                  50/50 exch+books blend    +11.8%    +151.2%   +139.4pp      16     6

              The all-source consensus is better calibrated by a factor of twenty, and it finds
              MORE bets across MORE races. It also scored best on log loss against 107 settled
              races (1.8829 at T-15, against 1.8881 for Betfair alone and 1.8926 for the exchange
              median) -- a result that was in hand before the cap was proposed and went unused.

              What remains is SANITY_EV = 0.50, which exists to catch a broken feed and nothing
              else. Anything between the entry threshold and that rail is a bet, not a suspect.

⚠ WHAT THIS DOES NOT PROVE. Rebuilt under this method Strategy 1 returned +90.6% on stake against
-10.3%, but the bootstrap interval on that difference is [-16.4, +231.3] and includes zero
(P(better) = 95.1%). Twenty-two settled bets settle nothing. The argument is that the strategy now
bets the population it was designed for -- ordinary horses with genuine extra places rather than
100/1 shots on standard terms -- and that its inputs pass tests the old ones fail.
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
    """⭐ THE RECOMMENDED FAIR PRICE. Median across every source except the one being bet.

    Excluding the book you are backing removes the direct circularity: you are pricing one
    bookmaker's outlier against the crowd, which is what a market consensus is for. It does not
    remove a COMMON bias -- if every book shades favourites, the consensus inherits it -- and the
    exchanges remain the independent check on that, which is what Part 1's whole method rests on.

    ⚠ The resulting book carries bookmaker margin and sums to about 1.24, not 1.03. Check it
    against MAX_OVERROUND_ALL, never MAX_OVERROUND. Using the exchange ceiling here silently
    rejects every race, which is exactly what happened the first time this was tested.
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
            raise BookRejected(
                f"fewer than {min_sources} exchanges priced a runner -- "
                "12 of 12 such races in the 21 Aug sample were also overround-bloated"
            )
        prices.append(p)
    if len(prices) < 5:
        raise BookRejected("no each-way market below 5 runners")
    o = overround(prices)
    if o > max_overround:
        raise BookRejected(f"book sums to {o:.4f}, above the {max_overround} guard -- a price is wrong")
    return normalise_power(prices)


def ev_is_sane(ev: float, rail: float = SANITY_EV) -> bool:
    """False only for edges so large the feed is more likely broken than the offer is good.

    ⚠ This is NOT the old +20% cap and must not be used as one. The observation that bets rated
    above +35% returned -100% (20 bets, none placed) was real but was never significant on its
    own -- mean modelled place probability was 7.9%, so zero placing is an 18.7% event. It was
    also a property of a BAD FAIR PRICE, and it largely disappears once the fair price is drawn
    from every source. Rejecting a high EV treats the symptom; repricing it treats the cause.
    """
    return ev <= rail
