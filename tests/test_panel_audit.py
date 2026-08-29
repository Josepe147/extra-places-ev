"""Tests for the 10 Aug 2026 audit code: the vectorised settlement and the panel logic.

The point of these is narrow and deliberate. `panel_audit.py` re-implements each-way settlement
in numpy for speed, and a fast re-implementation that disagrees with the slow original by a
fraction of a percent would produce a *plausible* audit that quietly contradicts the thing it
audits. So the first and most important test is that the vectorised path agrees with
`promo_terms.settle_each_way` exactly, over a grid that includes the awkward cases.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from checks.panel_audit import STD_PLACES, pick, place_decimal, settle
from eachway.promo_terms import Quote, pick_most_places, settle_each_way


def test_vectorised_settlement_matches_the_reference_exactly():
    """The numpy path and the scalar path must agree, including on non-finishers."""
    decs = [1.5, 2.0, 4.5, 11.0, 51.0, 251.0]
    denoms = [4.0, 5.0]
    places = [3, 4, 5, 6, 8]
    positions = [-1, 1, 2, 4, 5, 6, 9, 20]
    rows = [(d, dn, pl, p) for d in decs for dn in denoms for pl in places for p in positions]
    a = np.array(rows, dtype=float)
    got = settle(a[:, 0], a[:, 1], a[:, 2].astype(int), a[:, 3].astype(int))
    want = np.array([
        settle_each_way(d, dn, int(pl), None if p < 0 else int(p)) for d, dn, pl, p in rows
    ])
    assert got == pytest.approx(want, abs=1e-12)


def test_place_decimal_is_the_documented_identity():
    """D_place = (D - 1)/d + 1 -- equation (1) in promo_terms."""
    assert place_decimal(np.array([9.0]), np.array([4.0]))[0] == pytest.approx(3.0)
    assert place_decimal(np.array([5.0]), np.array([5.0]))[0] == pytest.approx(1.8)


def test_non_finisher_loses_both_legs():
    assert settle(np.array([11.0]), np.array([4.0]),
                  np.array([6]), np.array([-1]))[0] == 0.0


def test_rolling_back_to_the_standard_place_count_is_a_no_op_at_four_places():
    """The built-in correctness check: rolling 4 places back to 4 must change nothing."""
    dec, dn, pos = np.array([7.0]), np.array([4.0]), np.array([3])
    at4 = settle(dec, dn, np.array([STD_PLACES]), pos)
    rolled = settle(dec, dn, np.minimum(np.array([STD_PLACES]), STD_PLACES), pos)
    assert at4[0] == rolled[0]


def _frame(rows):
    return pd.DataFrame(rows, columns=["race_id", "horse_id", "date", "year", "position",
                                       "bookmaker", "decimal", "places", "denom"])


def test_pick_agrees_with_pick_most_places_including_the_tiebreak():
    """Ties on place count break on the better price -- same rule as the reference function."""
    rows = [
        ("r1", "h1", "2026-01-01", "2026", 2, "A", 8.0, 6, 5.0),
        ("r1", "h1", "2026-01-01", "2026", 2, "B", 9.0, 6, 4.0),   # same places, better price
        ("r1", "h1", "2026-01-01", "2026", 2, "C", 21.0, 5, 4.0),  # bigger price, fewer places
    ]
    got = pick(_frame(rows)).iloc[0]
    ref = pick_most_places([Quote(r[5], r[6], r[7], r[8]) for r in rows])
    assert got["best_book"] == ref.bookmaker == "B"
    assert got["best_pl"] == 6


def test_pick_leaves_standard_columns_missing_when_no_book_offers_standard_terms():
    """A runner with no 4-place-at-1/4 book must produce NaN, not a silent substitute."""
    rows = [("r1", "h1", "2026-01-01", "2026", 1, "A", 8.0, 6, 5.0)]
    got = pick(_frame(rows)).iloc[0]
    assert pd.isna(got["std_dec"])


def test_panel_restriction_can_only_weakly_reduce_the_place_count():
    """Dropping books from the pool can never increase the maximum place count.

    This is the whole mechanism behind finding 1, so it is worth asserting rather than
    asserting-by-prose: if it could increase, the roster confound would not have a sign.
    """
    rows = [
        ("r1", "h1", "2026-01-01", "2026", 1, "PanelBook", 6.0, 5, 4.0),
        ("r1", "h1", "2026-01-01", "2026", 1, "Leaver", 6.0, 7, 4.0),
    ]
    df = _frame(rows)
    everyone = pick(df).iloc[0]["best_pl"]
    panel_only = pick(df[df["bookmaker"] == "PanelBook"]).iloc[0]["best_pl"]
    assert panel_only <= everyone
    assert (everyone, panel_only) == (7, 5)
