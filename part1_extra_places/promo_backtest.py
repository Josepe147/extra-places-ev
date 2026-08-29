"""Realised each-way backtest over big-field handicaps, using OBSERVED bookmaker terms.

    python part1_extra_places/promo_backtest.py
    python part1_extra_places/promo_backtest.py --min-runners 16 --start 2025-08-01

This settles real bets against real finishing positions. Nothing is modelled. See
`eachway/promo_terms.py` for the derivation of the each-way identity and for why three
strategies are computed rather than two.

Output is a table of realised ROI per strategy, plus the constant-price place-count effect,
broken down by year and by the number of places the best book was offering.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eachway.promo_terms import (  # noqa: E402
    is_big_field_handicap,
    parse_quotes,
    runner_count,
    settle_runner,
    standard_terms,
)
from eachway.results_merge import load_positions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CARDS = ROOT / "data" / "live" / "racecards_pro"
RESULTS = ROOT / "data" / "live" / "results"


def load_results() -> dict:
    """Merged settlement: irishracing scrape (pre-Aug 2025) + Racing API (after).

    See eachway/results_merge.py -- the scrape INFERS finishing order from page
    order, which is unvalidated because the two windows do not overlap.
    """
    return load_positions(verbose=True)


def bootstrap_ci(race_pnls: list[list[float]], n_boot: int = 2000, seed: int = 12345):
    """Race-clustered bootstrap CI on ROI.

    Clustered on the RACE, not the bet: within a race the bets are strongly dependent (exactly
    one horse wins, so one runner's win leg paying implies every other's did not). Resampling
    individual bets would treat those as independent and misstate the interval.

    Note the direction, which is counter-intuitive and was got wrong once already: because
    within-race P&L is NEGATIVELY correlated, clustering here comes out *narrower* than a naive
    bet-level interval, not wider.

    `random.Random(seed)` is used deliberately -- never Python's builtin `hash()`, which is
    salted per process and would make runs irreproducible.
    """
    n = len(race_pnls)
    if n == 0:
        return (float("nan"), float("nan"))
    # Vectorised: a race only enters the ROI through its P&L total and its bet count, so
    # resampling races is resampling those two numbers. The pure-Python version below was
    # O(n_boot * n_races) list traversals and did not finish on the full sample.
    import numpy as np
    p = np.fromiter((sum(r) for r in race_pnls), float, n)
    c = np.fromiter((len(r) for r in race_pnls), float, n)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    rois = p[idx].sum(axis=1) / np.maximum(c[idx].sum(axis=1), 1e-9)
    return float(np.percentile(rois, 2.5)), float(np.percentile(rois, 97.5))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-runners", type=int, default=16)
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--course", default=None, help="substring filter, e.g. Cheltenham")
    args = ap.parse_args()

    results = load_results()
    print(f"results loaded for {len(results):,} races")

    # accumulators: strategy -> [profit, stake]; and per-race P&L for the bootstrap
    agg = defaultdict(lambda: [0.0, 0.0])
    per_year = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    by_places = defaultdict(lambda: [0.0, 0.0])
    by_places_std = defaultdict(lambda: [0.0, 0.0])
    race_pnl = defaultdict(list)
    n_races = n_runners = n_noquote = n_nostd = n_unsettled = 0
    dead_heats = 0
    books_seen = Counter()

    for fp in sorted(CARDS.glob("*.json.gz")):
        date = fp.stem
        if args.start and date < args.start:
            continue
        if args.end and date > args.end:
            continue
        with gzip.open(fp, "rt") as fh:
            cards = json.load(fh).get("racecards", [])
        for race in cards:
            if args.course and args.course.lower() not in (race.get("course") or "").lower():
                continue
            ok, runners = is_big_field_handicap(race, args.min_runners)
            if not ok:
                continue
            positions_for_race = results.get(race.get("race_id"))
            if not positions_for_race:
                continue
            positions = positions_for_race
            std_pl, std_dn = standard_terms(runner_count(race), True)
            n_races += 1
            year = date[:4]
            seen_pos = Counter(p for p in positions.values() if p)
            dead_heats += sum(1 for p, c in seen_pos.items() if c > 1)

            this_race = {"standard": [], "best": [], "best_at_standard": [],
                         "best_at_std_terms": []}
            for r in runners:
                hid = r.get("horse_id")
                quotes = parse_quotes(r.get("odds"))
                if not quotes:
                    n_noquote += 1
                    continue
                for q in quotes:
                    books_seen[q.bookmaker] += 1
                # DECIDED 11 Aug 2026 -- DROP, do not settle as a loser.
                # `positions.get(hid)` returns None both for "ran and did not complete" and for
                # "absent from the settlement source entirely". Passing the second into
                # settle_each_way books an UNKNOWN outcome at the WORST outcome, -100%. It was
                # 651 of 27,432 bets, and unevenly: 8.6% in 2023 against 0.2-0.4% later,
                # because the irishracing scrape joins on horse NAME and drops what it cannot
                # match while the API keys on its own id. So the bias tracked the settlement
                # SOURCE, not the sport, and any year-on-year series inherited it.
                # ⚠ Risk of dropping, stated rather than hidden: if missing-ness correlated
                # with the outcome this biases UPWARD. The sampled cases are ordinary runners
                # (Aintree, 17-21 books pricing them) and the concentration is in the
                # name-matched window, so the failure looks like the join, not the result.
                # `scripts/unsettled_runners.py` re-measures both readings on demand.
                if hid not in positions_for_race:
                    n_unsettled += 1
                    continue
                pos = positions.get(hid)
                o = settle_runner(quotes, pos, hid, std_pl, std_dn)
                n_runners += 1
                if o.standard is None:
                    n_nostd += 1
                for strat in ("standard", "best", "best_at_standard", "best_at_std_terms"):
                    val = getattr(o, strat)
                    if val is None:
                        continue
                    profit = val - 1.0
                    agg[strat][0] += profit
                    agg[strat][1] += 1.0
                    per_year[year][strat][0] += profit
                    per_year[year][strat][1] += 1.0
                    this_race[strat].append(profit)
                if o.best_places is not None and o.best is not None:
                    by_places[o.best_places][0] += o.best - 1.0
                    by_places[o.best_places][1] += 1.0
                    # Same runner, same price, rolled back to 4 places. Comparing raw ROI
                    # ACROSS place buckets is confounded -- races where a book goes to 6 places
                    # are systematically different races. Only the within-bucket difference is
                    # a clean read on what the extra places were worth.
                    if o.best_at_standard is not None:
                        by_places_std[o.best_places][0] += o.best_at_standard - 1.0
                        by_places_std[o.best_places][1] += 1.0
            for strat in this_race:
                if this_race[strat]:
                    race_pnl[strat].append(this_race[strat])

    def roi(pair):
        return 100.0 * pair[0] / pair[1] if pair[1] else float("nan")

    print(f"\nraces settled          : {n_races:,}")
    print(f"runner-bets settled    : {n_runners:,}")
    print(f"runners with no quotes : {n_noquote:,}")
    print(f"runners DROPPED, absent from settlement : {n_unsettled:,}  "
          f"(never booked as losers -- see the comment in main())")
    print(f"runners w/o a standard-terms book : {n_nostd:,}")
    print(f"dead-heated positions  : {dead_heats:,}  (win leg slightly overstated for these)")
    print(f"distinct bookmakers    : {len(books_seen)}")

    print("\n" + "=" * 74)
    print("REALISED ROI  (1 unit each-way per runner, no model, no selection)")
    print("=" * 74)
    labels = {
        "standard": "1. best STANDARD-TERMS offer in the market (4 @ 1/4)",
        "best": "2. MOST PLACES available (see pick_most_places)",
        "best_at_std_terms": "4. same book & price, real standard terms (4 @ 1/4)",
        "best_at_standard": "3. same book, price & fraction, rolled to 4 places",
    }
    for strat in ("standard", "best_at_standard", "best_at_std_terms", "best"):
        lo, hi = bootstrap_ci(race_pnl[strat])
        print(f"  {labels[strat]:52s} {roi(agg[strat]):+7.2f}%   "
              f"CI [{100*lo:+6.2f}, {100*hi:+6.2f}]   n={int(agg[strat][1]):,}")

    print("\n" + "=" * 74)
    print("WHAT WERE THE EXTRA PLACES WORTH?  THREE ANSWERS, ALL EXACT, ALL DIFFERENT")
    print("=" * 74)
    print("  Every one of these settles real bets against real finishing positions. Nothing")
    print("  below is modelled or estimated. They differ ONLY in what the promotional offer is")
    print("  being compared against -- and that is a choice, not a measurement, because the")
    print("  comparison bet is by definition the one you did not place.")
    print()
    print("  A. REALISABLE      2 minus 1   most places, vs the best standard-terms offer that")
    print("                                 actually existed in the market at the same moment.")
    print("                                 ⭐ QUOTE THIS ONE. Both sides are bets you could")
    print("                                 have placed. It is what a punter captures.")
    print("  B. SAME PRICE      2 minus 4   most places, vs the SAME book at real standard")
    print("                                 terms. Removes price shopping; credits you with a")
    print("                                 price only the promoting book was offering.")
    print("  C. DECOMPOSITION   2 minus 3   most places, vs the same book at the same price AND")
    print("                                 the same fraction, rolling back ONLY the place")
    print("                                 count. ⚠ The baseline is 4 places at 1/5 -- NOT a")
    print("                                 product anyone sells, and worse than standard terms.")
    print("                                 Correct as an isolation of the place count alone.")
    print("                                 NOT an answer to 'what was the promotion worth'.")
    print()
    for tag, other, why in (("A. REALISABLE   ", "standard", "vs best standard offer available"),
                            ("B. SAME PRICE   ", "best_at_std_terms", "vs same book at 4 @ 1/4"),
                            ("C. DECOMPOSITION", "best_at_standard", "vs same book at 4 @ its own 1/5")):
        if agg["best"][1] and agg[other][1]:
            print(f"  {tag} {roi(agg['best']) - roi(agg[other]):+7.2f}pp   ({why})")
    print()
    print("  ⚠ The gap between A and C is the each-way FRACTION, not the place count. Quoting C")
    print("     as the value of the promotion overstates it by roughly the same margin that")
    print("     scoring a 15-runner race against 4-place 'standard' terms understated it.")

    print("\n" + "=" * 74)
    print("BY YEAR  (⚠ bookmaker roster changes across years -- see module docstring)")
    print("=" * 74)
    print(f"  {'year':6s} {'standard':>12s} {'best terms':>12s} {'effect':>9s} {'bets':>8s}")
    for y in sorted(per_year):
        s, b = per_year[y]["standard"], per_year[y]["best"]
        bs = per_year[y]["best_at_standard"]
        eff = roi(b) - roi(bs) if b[1] and bs[1] else float("nan")
        print(f"  {y:6s} {roi(s):+11.2f}% {roi(b):+11.2f}% {eff:+8.2f}pp {int(b[1]):8,}")

    print("\n" + "=" * 74)
    print("BY PLACES OFFERED BY THE MOST-PLACES BOOK")
    print("=" * 74)
    print("  ⚠ Raw ROI is NOT comparable across these rows -- a race where a book goes to 6")
    print("    places is a different race. Only the last column is a clean read.")
    print(f"  {'places':>7s} {'at those places':>16s} {'rolled back to 4':>18s} {'effect':>9s} {'n':>8s}")
    for pl in sorted(by_places):
        a, b = by_places[pl], by_places_std[pl]
        eff = roi(a) - roi(b) if a[1] and b[1] else float("nan")
        print(f"  {pl:>7d} {roi(a):+15.2f}% {roi(b):+17.2f}% {eff:+8.2f}pp {int(a[1]):8,}")


if __name__ == "__main__":
    main()
