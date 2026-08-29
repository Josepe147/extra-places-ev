"""Realised each-way settlement against OBSERVED per-bookmaker terms.

WHY THIS MODULE EXISTS
======================
HEADLINE (26,781 bets, 16+ runner handicaps by archive `field_size`, 2023-2026):
    best STANDARD-TERMS offer available    -15.73%
    most places available                   -5.43%
    -> REALISABLE VALUE OF EXTRA PLACES    +10.30pp   <- QUOTE THIS ONE

⚠ Three baselines exist and they are NOT interchangeable. Rolling the most-places offer back to
4 places while keeping ITS OWN denominator gives -25.52% and an effect of +20.09pp -- but in
this population nearly every promotional offer is at 1/5, so that baseline is "4 places at 1/5",
a product nobody sells and worse than standard terms. It is a clean decomposition of the place
count alone and a wrong answer to "what was the promotion worth". Same book at real 4 @ 1/4:
+12.60pp. Corrected 11 Aug 2026; the docstring previously headlined +17.43pp.

⚠ WIDER POPULATION. `has_each_way_market` + the full `standard_terms` table cover 13,163 settled
races and 134,621 bets, nine times the above. Every field-size cell is positive in sample and
held out on 2026, all 20 CIs excluding zero. `checks/field_cells.py`.

🔴 THIS DOCSTRING PREVIOUSLY ENDED "The effect DECAYS over time: +20.92pp (2023), +21.96 (2024),
+15.29 (2025), +13.20 (2026)." RETIRED 10 Aug 2026. That series is a maximum taken over a
changing bookmaker panel -- see the fixed-panel warning further down this docstring, which was
written before the series was computed and then not applied. On the eleven books present in
every year the 2023->2026 change is +0.48pp, CI [-1.36, +2.26]. Sky Bet supplied the most
places on 62% of 2023 bets and 0% of 2026 bets because the vendor stopped carrying it, not
because it stopped promoting. `checks/panel_audit.py`, `AUDIT_2026-08-10.md` §1.

The original Tier 2 analysis could not observe each-way terms. It knew bookmaker prices and
finishing positions, so it asked a *counterfactual*:

    "if a bookmaker had paid 5 places instead of 4, what would the return have been?"

That is why the headline is quoted as a scenario ("+1 place", "+2 places") and why the banned
+26% figure is dangerous -- nobody offers +2 places on every race, so the scenario was never a
strategy anyone could have executed.

The Racing API archive removes the counterfactual. Every runner carries an `odds[]` array with
one entry per bookmaker, and each entry carries the terms that bookmaker was actually offering:

    {bookmaker, fractional, decimal, ew_places, ew_denom, updated, history[]}

So "+2 places" stops being an assumption and becomes an observation: on a 22-runner Cheltenham
handicap in 2026, eleven books were on 4 places, nineteen on 5 and one on 6, all at the same
time. This module settles each-way bets against those observed terms and real finishing
positions.

WHAT IS AND IS NOT MODELLED
===========================
Nothing here is modelled. There is no Plackett-Luce, no Harville, no probability estimate of any
kind. A bet either won, placed, or lost, and the arithmetic is the bookmaker's own settlement
rule. This is the *realised* half of the project's realised-vs-modelled distinction, and it is
the half that survives an attack on the place model.

THE EACH-WAY BET, DERIVED
=========================
An each-way bet is two bets of equal stake:

  * the WIN leg, at the quoted odds, paying if the horse finishes 1st;
  * the PLACE leg, at a *fraction* of the quoted odds, paying if the horse finishes within the
    first `ew_places`.

Writing decimal odds as `D` and the each-way denominator as `d` (so `ew_denom = 4` means "one
quarter the odds"), the fractional part of the price is `D - 1`, and the place leg's decimal
odds are

    D_place = (D - 1) / d + 1                                                        (1)

This is the identity `O' = (O-1)f + 1` from TIER2_DESIGN.md with `f = 1/d`. It is worth being
able to re-derive: the "+1" is the returned stake, and only the profit part is divided.

Staking one unit each-way means half a unit on each leg, so total stake is 1 and the return is

    R = 0.5 * D * [finish == 1] + 0.5 * D_place * [finish <= ew_places]              (2)

WHY EXTRA PLACES INVERT THE SIGN
================================
At standard terms the place leg is a losing bet -- bookmakers price places off the win market
with an overround, and the fraction `1/d` is chosen so that it is. Adding places does not change
`D` or `d`; it only widens the set of outcomes that pay. So each extra place is a strictly
positive addition to (2) at unchanged cost. The question is never *whether* extra places help,
only whether they help by more than the overround takes -- which is an empirical quantity, and
is what this module measures.

THE THREE STRATEGIES, AND WHY THE THIRD ONE MATTERS
===================================================
Price and terms are bundled: a book offering 6 places may also be offering a shorter price, so
comparing "best terms" against "standard terms" confounds the two. Three settlements are
therefore computed per runner:

  1. `standard`  -- best price among books offering the *standard* terms for the race type.
  2. `best`      -- the book offering the MOST PLACES (ties on price). NOT the best offer:
                    it ignores the each-way denominator. See pick_most_places.
  3. `best_at_standard` -- the SAME book and SAME price as (2), but settled as though it had
                    offered only standard places.

(2) minus (3) isolates the place-count effect **at constant price**. (2) minus (1) is what a
punter actually experienced, price differences included. Quoting only one of these is how the
old analysis ended up with a number it could not defend.

STANDARD TERMS
==============
`standard_terms()` now implements the FULL UK table, not just the 16+ handicap row. ⚠ Until
11 Aug 2026 it implemented that one row and raised for everything else, and the unwritten
branches silently became the project's sample definition -- 1,437 races out of 39,987. See that
function's docstring for the table and for the availability figures that justified extending.

KNOWN LIMITATIONS -- state these before anyone finds them
=========================================================
* Terms are a **snapshot near the off**, not an officially settled figure (the vendor said so
  explicitly). When a promotion appeared is unknowable from this archive.
* Bookmaker rosters change across the archive (25 books in 2023, 41 in 2025). Any time series
  must be computed on a **fixed panel** of books present throughout, or composition change will
  be mistaken for behaviour change. ⚠ This warning was ignored once already, by the version of
  this very docstring that published a decay series. `checks/panel_audit.py` enforces it.
* ⚠ `standard_terms()` is only correct if the runner count handed to it is the number that went
  to post. Callers currently pass a count derived from the `jockey == "NON-RUNNER"` flag, which
  over-states the field by ~7%; the archive's own `field_size` matches the settlement record on
  93.5% of 13,960 races against that flag's 55.9%. ⚠ Same vendor on both sides, so a consistency
  check rather than an independent validation. FIXED 11 Aug 2026 -- callers now use
  `runner_count`. See `checks/field_size_check.py::which_count_matches_settlement`.
* ⚠ `settle_each_way(position=None)` means "did not complete". Callers that pass
  `positions.get(horse_id)` also route "not in the settlement source at all" down that path,
  which books an unknown outcome at -100%. See `checks/unsettled_runners.py`.
* 2024 books are **incomplete** -- roughly 10% of runners carry no prices, and 7 of 9 Cheltenham
  2024 big-field handicaps are missing at least one runner. Realised settlement on priced
  runners is unaffected; anything needing the whole field (overround) is not.
* Sky Bet and Paddy Power are absent from later years, and both promote extra places, so
  measured promotional availability is a **lower bound**.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

# Exchanges and spread firms: they appear in `odds[]` but do not offer each-way terms in the
# bookmaker sense, so they must never be selected as an each-way counterparty.
NON_BOOKMAKERS = {
    "Betfair Exchange", "Matchbook", "Smarkets", "SmarketsSBK", "Betdaq",
    "SportingIndex", "Sporting Index", "Spreadex",
}

# UK industry standard for a handicap of 16+ runners.
STANDARD_PLACES_BIG_HANDICAP = 4
STANDARD_DENOM_BIG_HANDICAP = 4


def standard_terms(n_runners: int, is_handicap: bool) -> tuple[int, int]:
    """(places, denominator) for UK/IRE industry-standard each-way terms. Full table.

    ⚠ EXTENDED 11 Aug 2026, AND THE OLD VERSION IS WHY THE PROJECT ONLY EVER LOOKED AT 16+.
    This function used to implement the 16+ handicap rule alone and RAISE for everything else.
    Refusing to guess was right; the mistake was that the missing branches silently became the
    project's sample definition. Part 2 analysed 1,437 races out of an archive of 39,987 --
    3.6% -- because of an unwritten `elif`, not because of anything measured.

    Measured before extending, on a 1-in-6 day sample, deliberately using ONLY the offers and
    no outcomes, so the decision cannot be accused of chasing returns:

        field / type      races     % of runners with an above-standard offer
        12-15 handicap    ~5,800                  99.9%
        16-19 handicap    ~1,160                  99.6%
        20+   handicap      ~460                  99.0%
        8-11  handicap   ~12,500                  58.7%
        12-15 non-hcap    ~3,300                  41.7%
        8-11  non-hcap    ~6,700                  19.3%

    Promotional extra places are as close to universal on 12-15 runner handicaps as on 16+, and
    there are roughly four times as many of them.

    THE TABLE (UK/IRE, standard across the industry):
        1-4  runners            win only, no place market  -> raises
        5-7  runners            2 places @ 1/4
        8-11 runners            3 places @ 1/5
        12-15 handicap          3 places @ 1/4     (non-handicap stays 3 @ 1/5)
        16+  handicap           4 places @ 1/4     (non-handicap stays 3 @ 1/5)

    ⚠ The 12-15 and 16+ rows are HANDICAP-ONLY. A 20-runner maiden is still 3 places at 1/5, so
    an offer of 4 places there IS promotional -- exactly the confusion that made the old
    single-branch version feel safe.
    """
    if n_runners < 5:
        raise ValueError(
            f"no each-way market below 5 runners (got n_runners={n_runners})"
        )
    if n_runners <= 7:
        return 2, 4
    if n_runners <= 11:
        return 3, 5
    if not is_handicap:
        return 3, 5
    if n_runners <= 15:
        return 3, 4
    return STANDARD_PLACES_BIG_HANDICAP, STANDARD_DENOM_BIG_HANDICAP


def is_handicap(race: dict) -> bool:
    """Handicap or not. Terms differ by it above 11 runners, so it is not cosmetic."""
    text = (race.get("race_name") or "") + " " + str(race.get("type") or "")
    return "handicap" in text.lower()


def field_bucket(n: int) -> str:
    """Pre-registered field-size cells. Fixed here so no analysis can redraw them later."""
    if n <= 7:
        return "05-07"
    if n <= 11:
        return "08-11"
    if n <= 15:
        return "12-15"
    if n <= 19:
        return "16-19"
    return "20+"


def has_each_way_market(race: dict, min_runners: int = 5) -> tuple[bool, list]:
    """(qualifies, runners-to-iterate) for ANY race with a standard each-way market.

    The general-population counterpart to `is_big_field_handicap`. Use this when the question is
    "where is the promotion, and where is it worth anything" rather than "reproduce the old
    16+ result". Cells must be reported in full -- see `checks/field_cells.py`, which prints
    every cell including the losing ones, because showing only the good cells is how a slice
    chosen after the fact gets mistaken for a finding.
    """
    n = runner_count(race)
    return (n is not None and n >= min_runners), live_runners(race)


def runner_count(race: dict) -> Optional[int]:
    """How many runners actually went to post. Decided 11 Aug 2026: the archive's `field_size`.

    Until this function existed, five call sites each computed their own count as
    `len(runners) - those flagged jockey == "NON-RUNNER"`. That flag under-detects withdrawals:
    it NEVER undercounts and over-counts by about 7%. Checked against the number of runners
    present in the settlement record over 13,960 races, `field_size` matches 93.5% of the time
    against the flag's 55.9%, and 397 of 1,834 settled races (21.6%) were being admitted to a "16+ runner"
    population with real fields as small as nine.

    ⚠ HONEST LIMIT ON THAT EVIDENCE. `field_size` and `/v1/results` come from the same vendor
    and, for the racecards, the same JSON document -- so 93.5% is a within-vendor consistency
    check, not an independent validation. The independent number is irishracing's own parsed
    field size, which agrees with `field_size` on 829 of 1,028 scraped races (80.6%), stable
    across years. The reason to prefer `field_size` is not that it is proven correct in the
    world; it is that it is **the count the settlement records are keyed to**, and a settlement
    join should use the settlement source's own notion of who ran.

    Returns None when the archive has no usable value, so callers can exclude rather than guess.
    """
    try:
        n = int(race.get("field_size"))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def live_runners(race: dict) -> list:
    """Runners with the explicit non-runner flag removed.

    Still needed for iteration -- `field_size` is a count, not a list, and the archive gives no
    other way to know WHICH declared runners were withdrawn. So the count and the list come from
    different places, which is ugly and is the reason `is_big_field_handicap` tests the count and
    not `len()` of this. Unflagged non-runners survive here, but they carry an empty `odds[]` and
    are dropped downstream for having no quotes.
    """
    return [r for r in race.get("runners", [])
            if str(r.get("jockey", "")).upper() != "NON-RUNNER"]


def is_big_field_handicap(race: dict, min_runners: int = 16) -> tuple[bool, list]:
    """(qualifies, runners-to-iterate) for the Part 2 population. The one authoritative version.

    Qualification is tested on `runner_count`, NOT on the length of the returned list -- see
    `live_runners` for why those differ.
    """
    n = runner_count(race)
    text = (race.get("race_name") or "") + " " + str(race.get("type") or "")
    handicap = "handicap" in text.lower()
    return (handicap and n is not None and n >= min_runners), live_runners(race)


def place_decimal(decimal_odds: float, denom: float) -> float:
    """Decimal odds of the place leg:  D_place = (D - 1)/d + 1.   See equation (1)."""
    if denom <= 0:
        raise ValueError(f"each-way denominator must be positive, got {denom}")
    return (decimal_odds - 1.0) / denom + 1.0


def settle_each_way(
    decimal_odds: float,
    denom: float,
    places: int,
    finish_position: Optional[int],
) -> float:
    """Return the payout of a ONE-UNIT each-way bet (0.5 win + 0.5 place).

    `finish_position` is None for a non-finisher (PU, F, UR, ...), which loses both legs.
    Returns gross return, not profit; profit is this minus the 1.0 staked.
    """
    if finish_position is None:
        return 0.0
    ret = 0.0
    if finish_position == 1:
        ret += 0.5 * decimal_odds
    if finish_position <= places:
        ret += 0.5 * place_decimal(decimal_odds, denom)
    return ret


@dataclass
class Quote:
    """One bookmaker's offer on one runner."""
    bookmaker: str
    decimal: float
    places: int
    denom: float

    @property
    def is_promotional(self) -> bool:
        return self.places > STANDARD_PLACES_BIG_HANDICAP


def parse_quotes(odds_entries: Iterable[dict]) -> list[Quote]:
    """Turn a runner's raw `odds[]` array into usable Quotes, dropping what cannot be used.

    Entries are discarded when the bookmaker is an exchange, or when any of decimal / ew_places /
    ew_denom is missing or unparseable. Discarding is deliberate and silent-by-count: the caller
    reports how many were dropped rather than this function guessing a default.
    """
    out: list[Quote] = []
    for e in odds_entries or []:
        bk = (e.get("bookmaker") or "").strip()
        if not bk or bk in NON_BOOKMAKERS:
            continue
        try:
            dec = float(e.get("decimal"))
            pl = int(e.get("ew_places"))
            dn = float(e.get("ew_denom"))
        except (TypeError, ValueError):
            continue
        if dec <= 1.0 or pl <= 0 or dn <= 0:
            continue
        out.append(Quote(bookmaker=bk, decimal=dec, places=pl, denom=dn))
    return out


def pick_standard(quotes: list[Quote], std_places: int, std_denom: int) -> Optional[Quote]:
    """Best price among books offering exactly the standard terms."""
    elig = [q for q in quotes if q.places == std_places and q.denom == std_denom]
    return max(elig, key=lambda q: q.decimal) if elig else None


def pick_most_places(quotes: list[Quote]) -> Optional[Quote]:
    """The book offering the MOST PLACES; ties broken on the better price.

    ⚠ This is deliberately NOT "the best offer", and was mis-named as such until 7 Aug 2026.
    It ignores the each-way denominator, which matters as much as the place count: 1/4 pays 25%
    more on the place leg than 1/5. A real example from Cheltenham 2026 --

        Midnite       8.50   6 places at 1/5   ->  EV +0.75%
        William Hill  9.00   5 places at 1/4   ->  EV +3.11%

    -- so this function returns Midnite while the better bet is William Hill.

    It is kept, correctly named, because the place-count measurement genuinely needs it: pairing
    it with `settle_runner`'s `best_at_standard` holds the SAME book's price AND denominator
    fixed and varies only the number of places, which isolates the place-count effect. Ranking
    offers properly requires probabilities, and probabilities are deliberately absent from this
    module -- see `fair_value.offer_ev` for the EV-ranked selection.
    """
    return max(quotes, key=lambda q: (q.places, q.decimal)) if quotes else None


# Backwards-compatible alias. The old name overstated what the function does; new code should
# use pick_most_places.
pick_best_terms = pick_most_places


@dataclass
class RunnerOutcome:
    """Settlement of one runner under all three strategies. Stakes are 1.0 unit each."""
    horse_id: str
    position: Optional[int]
    standard: Optional[float] = None          # return under strategy 1
    best: Optional[float] = None              # return under strategy 2
    best_at_standard: Optional[float] = None  # return under strategy 3
    best_at_std_terms: Optional[float] = None  # return under strategy 4
    best_places: Optional[int] = None
    best_book: Optional[str] = None
    standard_book: Optional[str] = None


def settle_runner(
    quotes: list[Quote],
    position: Optional[int],
    horse_id: str,
    std_places: int,
    std_denom: int,
) -> RunnerOutcome:
    """Apply all three strategies to a single runner."""
    out = RunnerOutcome(horse_id=horse_id, position=position)

    q_std = pick_standard(quotes, std_places, std_denom)
    if q_std is not None:
        out.standard = settle_each_way(q_std.decimal, q_std.denom, q_std.places, position)
        out.standard_book = q_std.bookmaker

    q_best = pick_best_terms(quotes)
    if q_best is not None:
        out.best = settle_each_way(q_best.decimal, q_best.denom, q_best.places, position)
        # Same book, same price, same fraction -- only the place count is rolled back. This is
        # the constant-price comparison; using q_std's price here would reintroduce the confound.
        out.best_at_standard = settle_each_way(
            q_best.decimal, q_best.denom, min(q_best.places, std_places), position
        )
        # Strategy 4: same book, same price, but the REAL industry-standard terms -- 4 places
        # AND the standard 1/4 fraction. Added 11 Aug 2026. Strategy 3 rolls the place count
        # back while keeping the promotional offer's own denominator, and in this population
        # nearly every promotional offer is at 1/5, so strategy 3's baseline is "4 places at
        # 1/5" -- a product nobody sells and WORSE than standard terms. That makes 2 minus 3 a
        # clean decomposition and a bad answer to "what was the promotion worth", because the
        # comparison bet could not have been placed. See the four-way table in part1_extra_places/promo_backtest.py.
        out.best_at_std_terms = settle_each_way(
            q_best.decimal, std_denom, min(q_best.places, std_places), position
        )
        out.best_places = q_best.places
        out.best_book = q_best.bookmaker

    return out


def parse_position(raw) -> Optional[int]:
    """Finishing position, or None for a non-finisher.

    Positions arrive as strings. Numeric strings are placings; PU/F/UR/BD/RO/SU and friends are
    non-completions and lose. A dead-heat is reported by the feed as the shared position, which
    is the correct behaviour for a place bet but OVERSTATES a dead-heated win leg -- bookmakers
    settle dead heats at reduced stake. Dead heats are rare enough not to move a headline, and
    are counted separately by the caller rather than silently corrected here.
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or not s.isdigit():
        return None
    v = int(s)
    return v if v > 0 else None
