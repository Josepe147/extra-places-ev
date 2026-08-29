"""Tests for realised each-way settlement against observed bookmaker terms.

The failure mode this project keeps hitting is not arithmetic -- it is a plausible-looking
calculation that answers a slightly different question. So these tests check the *identities*
and the *invariants*, not just a handful of numbers.
"""
from __future__ import annotations

import pytest

from eachway.promo_terms import (
    Quote,
    parse_position,
    parse_quotes,
    pick_best_terms,
    pick_standard,
    place_decimal,
    settle_each_way,
    settle_runner,
    standard_terms,
)

# --------------------------------------------------------------------------- the identity

def test_place_decimal_matches_the_derivation():
    """D_place = (D-1)/d + 1.  10.0 at 1/4 -> 9/4 + 1 = 3.25."""
    assert place_decimal(10.0, 4) == pytest.approx(3.25)
    assert place_decimal(21.0, 5) == pytest.approx(5.0)


def test_place_decimal_of_evens_at_full_odds_is_the_win_price():
    """d = 1 means the place leg pays full odds, so it must equal D exactly."""
    for d in (2.0, 5.5, 13.0, 101.0):
        assert place_decimal(d, 1) == pytest.approx(d)


def test_place_decimal_never_returns_less_than_stake():
    """A place price below 1.0 would mean losing money on a winning bet."""
    for dec in (1.01, 2.0, 51.0, 251.0):
        for den in (1, 2, 4, 5):
            assert place_decimal(dec, den) > 1.0


def test_place_decimal_rejects_nonsense_denominator():
    with pytest.raises(ValueError):
        place_decimal(5.0, 0)


# --------------------------------------------------------------------------- settlement

def test_winner_collects_both_legs():
    """10.0, 1/4, 4 places, won: 0.5*10 + 0.5*3.25 = 6.625 back on 1.0 staked."""
    assert settle_each_way(10.0, 4, 4, 1) == pytest.approx(6.625)


def test_placed_but_not_won_collects_only_the_place_leg():
    assert settle_each_way(10.0, 4, 4, 3) == pytest.approx(0.5 * 3.25)


def test_finishing_outside_the_places_returns_nothing():
    assert settle_each_way(10.0, 4, 4, 5) == 0.0


def test_non_finisher_returns_nothing():
    assert settle_each_way(10.0, 4, 4, None) == 0.0


def test_the_boundary_place_pays_and_the_next_one_does_not():
    """Off-by-one here would silently move every number in the project."""
    assert settle_each_way(10.0, 4, 5, 5) > 0.0
    assert settle_each_way(10.0, 4, 5, 6) == 0.0


def test_extra_places_are_weakly_monotone_for_every_finish_position():
    """The core economic claim: adding places can never reduce the return.

    Cost is unchanged and the paying set only grows, so return must be non-decreasing in
    `places` for any fixed outcome. If this ever fails the settlement logic is wrong.
    """
    for pos in list(range(1, 12)) + [None]:
        rets = [settle_each_way(12.0, 5, p, pos) for p in range(1, 9)]
        assert all(b >= a for a, b in zip(rets, rets[1:])), (pos, rets)


def test_extra_places_strictly_help_exactly_when_they_cover_the_finish():
    assert settle_each_way(12.0, 5, 6, 6) > settle_each_way(12.0, 5, 5, 6)
    assert settle_each_way(12.0, 5, 6, 7) == settle_each_way(12.0, 5, 5, 7)


# --------------------------------------------------------------------------- selection

def _quotes():
    return [
        Quote("Bet365", 11.0, 6, 5),
        Quote("Coral", 13.0, 5, 5),
        Quote("Betfred", 12.0, 4, 4),
        Quote("William Hill", 15.0, 4, 4),
    ]


def test_best_terms_prefers_places_over_price():
    """Places first, then price -- that is the strategy being measured, and it is not the
    same as 'best price'. William Hill is the biggest number here and must NOT be chosen."""
    assert pick_best_terms(_quotes()).bookmaker == "Bet365"


def test_best_terms_breaks_ties_on_price():
    q = [Quote("A", 10.0, 5, 5), Quote("B", 14.0, 5, 5)]
    assert pick_best_terms(q).bookmaker == "B"


def test_standard_picks_best_price_among_standard_terms_only():
    """Must ignore the enhanced books entirely, and take the best price of what remains."""
    assert pick_standard(_quotes(), 4, 4).bookmaker == "William Hill"


def test_standard_returns_none_when_no_book_offers_standard_terms():
    q = [Quote("A", 10.0, 6, 5), Quote("B", 11.0, 5, 5)]
    assert pick_standard(q, 4, 4) is None


def test_empty_quotes_select_nothing():
    assert pick_best_terms([]) is None
    assert pick_standard([], 4, 4) is None


# --------------------------------------------------------------------------- parsing

def test_exchanges_are_never_treated_as_each_way_counterparties():
    raw = [
        {"bookmaker": "Betfair Exchange", "decimal": "10", "ew_places": "4", "ew_denom": "4"},
        {"bookmaker": "Smarkets", "decimal": "10", "ew_places": "4", "ew_denom": "4"},
        {"bookmaker": "Bet365", "decimal": "10", "ew_places": "4", "ew_denom": "4"},
    ]
    assert [q.bookmaker for q in parse_quotes(raw)] == ["Bet365"]


def test_unusable_entries_are_dropped_not_defaulted():
    """Empty ew fields are common in the feed. Guessing a default would invent terms."""
    raw = [
        {"bookmaker": "A", "decimal": "10", "ew_places": "", "ew_denom": "4"},
        {"bookmaker": "B", "decimal": "10", "ew_places": "4", "ew_denom": ""},
        {"bookmaker": "C", "decimal": "", "ew_places": "4", "ew_denom": "4"},
        {"bookmaker": "D", "decimal": "1", "ew_places": "4", "ew_denom": "4"},
        {"bookmaker": "E", "decimal": "10", "ew_places": "4", "ew_denom": "4"},
    ]
    assert [q.bookmaker for q in parse_quotes(raw)] == ["E"]


def test_parse_quotes_handles_missing_array():
    assert parse_quotes(None) == []
    assert parse_quotes([]) == []


# --------------------------------------------------------------------------- positions

@pytest.mark.parametrize("raw,expected", [
    ("1", 1), ("12", 12), ("PU", None), ("F", None), ("UR", None),
    ("", None), (None, None), ("0", None), ("  3  ", 3),
])
def test_position_parsing(raw, expected):
    assert parse_position(raw) == expected


# --------------------------------------------------------------------------- invariants

def test_rolling_back_to_standard_is_a_noop_when_best_is_already_standard():
    """This is the invariant that shows up as the +0.00pp row in the 4-places bucket.
    If that row is ever non-zero, the constant-price comparison is broken."""
    q = [Quote("A", 12.0, 4, 4)]
    for pos in (1, 2, 4, 5, None):
        o = settle_runner(q, pos, "h", 4, 4)
        assert o.best == pytest.approx(o.best_at_standard)


def test_best_at_standard_uses_the_best_books_price_not_the_standard_books():
    """The whole point of strategy 3 is to hold price constant. If it silently used the
    standard book's price the place-count effect would absorb a price difference."""
    q = [Quote("Enhanced", 20.0, 6, 5), Quote("Standard", 8.0, 4, 4)]
    o = settle_runner(q, 3, "h", 4, 4)
    # placed 3rd: strategy 3 must pay on Enhanced's 20.0 price, not Standard's 8.0
    assert o.best_at_standard == pytest.approx(0.5 * place_decimal(20.0, 5))
    assert o.standard == pytest.approx(0.5 * place_decimal(8.0, 4))


def test_standard_terms_full_uk_table():
    """The whole UK/IRE table. Extended 11 Aug 2026.

    ⚠ This test previously asserted that `standard_terms` RAISES for anything but a 16+ runner
    handicap, and that it does so deliberately. Refusing to guess was right, but the unwritten
    branches had quietly become the project's sample definition -- Part 2 analysed 1,437 races
    out of 39,987 because of a missing `elif`, not because of anything measured. The refusal is
    kept where it is genuinely correct (no each-way market below 5 runners) and replaced with
    the real table everywhere else.
    """
    assert standard_terms(5, True) == (2, 4)
    assert standard_terms(7, False) == (2, 4)
    assert standard_terms(8, True) == (3, 5)
    assert standard_terms(11, False) == (3, 5)
    # 12-15 splits on handicap; non-handicaps stay at 3 @ 1/5 all the way up
    assert standard_terms(12, True) == (3, 4)
    assert standard_terms(15, True) == (3, 4)
    assert standard_terms(15, False) == (3, 5)
    assert standard_terms(16, True) == (4, 4)
    assert standard_terms(24, True) == (4, 4)
    assert standard_terms(20, False) == (3, 5)


def test_standard_terms_still_refuses_where_there_is_no_market():
    """Below 5 runners there is no each-way market at all, so there is nothing to return."""
    for n in (0, 1, 4):
        with pytest.raises(ValueError):
            standard_terms(n, True)


def test_a_four_place_offer_is_promotional_in_a_big_NON_handicap():
    """The trap the single-branch version hid: 4 places is standard at 16+ ONLY for handicaps.

    A 20-runner maiden is 3 places at 1/5, so a book offering 4 places there IS running a
    promotion. Treating the 16+ rule as field-size-only would score that as standard terms.
    """
    assert standard_terms(20, False) == (3, 5)
    assert standard_terms(20, True) == (4, 4)


def test_a_hand_worked_race():
    """Three runners, hand-computed, no library help.

    Horse A: 21.0 at 1/5, best book 6 places, finished 6th.
        win leg   : loses
        place leg : 6th <= 6, pays (21-1)/5 + 1 = 5.0, staked 0.5 -> 2.5
        rolled back to 4 places: 6th > 4 -> 0.0
    Horse B: 5.0 at 1/4, best book 4 places, won.
        0.5*5.0 + 0.5*((5-1)/4+1) = 2.5 + 1.0 = 3.5
    Horse C: 34.0 at 1/5, best book 5 places, finished last.
        0.0 either way
    """
    a = settle_runner([Quote("X", 21.0, 6, 5)], 6, "A", 4, 4)
    assert a.best == pytest.approx(2.5)
    assert a.best_at_standard == pytest.approx(0.0)

    b = settle_runner([Quote("Y", 5.0, 4, 4)], 1, "B", 4, 4)
    assert b.best == pytest.approx(3.5)
    assert b.best_at_standard == pytest.approx(3.5)

    c = settle_runner([Quote("Z", 34.0, 5, 5)], 19, "C", 4, 4)
    assert c.best == pytest.approx(0.0)

    # total staked 3.0, returned 2.5 + 3.5 + 0.0 = 6.0 -> +100% ROI on these three
    total = a.best + b.best + c.best
    assert total == pytest.approx(6.0)
    assert (total - 3.0) / 3.0 == pytest.approx(1.0)
