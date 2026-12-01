"""The headline result, in one command: what promotional extra places were worth.

    python part1_extra_places/headline.py
    python part1_extra_places/headline.py --min-runners 16 --start 2023-01-01

WHAT THIS ANSWERS
=================
UK and Irish bookmakers advertise extra each-way places on big-field handicaps. Standard terms
on a 16+ runner handicap are 4 places at 1/4; a book running a promotion might offer 5, 6 or 7.
The question is simply: across every such race we have data for, what did taking the promotion
actually return against taking the best standard offer instead?

Nothing here is modelled. Real bookmaker prices, real terms, real finishing positions.

WHY FOUR ROWS AND NOT TWO
=========================
Row 2 minus row 1 is the main result, because both rows are offers recorded in the archive.
That does not show they could still be taken. The other two rows exist to stop a tempting
mistake:

  row 3  same book, same price, place count rolled back, KEEPING the promotion's own fraction.
         Where that fraction is 1/5, row 3 is worse than standard terms. It is a clean
         DECOMPOSITION and a bad answer to "what was the promotion worth".
  row 4  same book, same price, at the REAL industry standard of 4 places at 1/4.

Quoting row 2 minus row 3 inflates the effect by roughly ten points. It is the sort of number
that survives right up until someone asks which bookmaker was offering it.

⚠ The headline is a DIFFERENCE. It is +10.3pp against the best standard terms actually
available, and both sides still lost money. Choosing which runners to back is a separate
question, and no profitable way of doing it has been shown. See ../README.md.

The heavy lifting is in `eachway/promo_terms.py`, which is unit tested. This file is
deliberately thin: it selects the population, loops, and totals. If you want the derivation of
the each-way identity or the decisions behind the edge cases, read that module.
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eachway.promo_terms import (  # noqa: E402
    is_big_field_handicap,
    parse_quotes,
    runner_count,
    settle_runner,
    standard_terms,
)
from eachway.results_merge import load_positions  # noqa: E402

CARDS = ROOT / "data" / "live" / "racecards_pro"
STRATEGIES = [
    ("standard",          "best STANDARD-TERMS offer available"),
    ("best",              "MOST PLACES available"),
    ("best_at_standard",  "same book, price AND fraction, 4 places"),
    ("best_at_std_terms", "same book & price, real 4 places @ 1/4"),
]


def bootstrap_ci(race_pnls, n_boot=2000, seed=12345):
    """Race-clustered percentile CI on ROI.

    Clustered by RACE, not by bet: runners in the same race share a result, so treating bets as
    independent would understate the interval. Every runner in a resampled race comes with it.
    """
    if not race_pnls:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    n, out = len(race_pnls), []
    for _ in range(n_boot):
        profit = stake = 0.0
        for _ in range(n):
            for p in race_pnls[rng.randrange(n)]:
                profit += p
                stake += 1.0
        out.append(100.0 * profit / stake if stake else 0.0)
    out.sort()
    return out[int(0.025 * n_boot)], out[int(0.975 * n_boot)]


def gap_ci(race_pairs, n_boot=2000, seed=12345):
    """Race-clustered percentile CI on the gain: most-places ROI minus best-standard ROI.

    Both sides are resampled together, so each draw compares them on the same races.
    """
    if not race_pairs:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    totals = [(sum(std), len(std), sum(best), len(best)) for std, best in race_pairs]
    n, out = len(totals), []
    for _ in range(n_boot):
        sp = ss = bp = bs = 0.0
        for _ in range(n):
            a, b, c, d = totals[rng.randrange(n)]
            sp += a
            ss += b
            bp += c
            bs += d
        if ss and bs:
            out.append(100.0 * (bp / bs - sp / ss))
    out.sort()
    return out[int(0.025 * len(out))], out[int(0.975 * len(out))]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--min-runners", type=int, default=16)
    ap.add_argument("--start", default=None, help="ISO date, inclusive")
    ap.add_argument("--end", default=None)
    a = ap.parse_args()

    positions = load_positions(verbose=True)
    agg = defaultdict(lambda: [0.0, 0.0])        # strategy -> [profit, stake]
    race_pnl = defaultdict(list)
    race_pairs = []                              # one (standard, most places) pair per race
    n_races = n_bets = n_unsettled = 0

    for fp in sorted(CARDS.glob("*.json.gz")):
        day = fp.name[:10]                       # fp.stem still ends in ".json"
        if (a.start and day < a.start) or (a.end and day > a.end):
            continue
        for race in json.load(gzip.open(fp, "rt")).get("racecards", []):
            ok, runners = is_big_field_handicap(race, a.min_runners)
            if not ok:
                continue
            settled = positions.get(race.get("race_id"))
            if not settled:
                continue
            std_pl, std_dn = standard_terms(runner_count(race), True)
            n_races += 1
            this_race = defaultdict(list)
            for r in runners:
                hid = r.get("horse_id")
                quotes = parse_quotes(r.get("odds"))
                if not quotes:
                    continue
                # A horse absent from the settlement source is UNKNOWN, not a loser. Booking it
                # at -100% was 651 of 27,432 bets and concentrated in the window settled by a
                # name-matched scrape, so the bias tracked the DATA SOURCE rather than the sport.
                # Dropping risks bias upward if missingness correlates with outcome; the sampled
                # cases are ordinary runners, so the failure looks like the join, not the result.
                if hid not in settled:
                    n_unsettled += 1
                    continue
                o = settle_runner(quotes, settled.get(hid), hid, std_pl, std_dn)
                n_bets += 1
                for key, _ in STRATEGIES:
                    val = getattr(o, key)
                    if val is None:
                        continue
                    agg[key][0] += val - 1.0
                    agg[key][1] += 1.0
                    this_race[key].append(val - 1.0)
            for key, pnls in this_race.items():
                race_pnl[key].append(pnls)
            race_pairs.append((this_race.get("standard", []), this_race.get("best", [])))

    def roi(k):
        return 100.0 * agg[k][0] / agg[k][1] if agg[k][1] else float("nan")

    print(f"\n{n_races:,} races, {n_bets:,} settled runners, {n_unsettled:,} dropped as unsettled")
    print(f"population: handicaps with {a.min_runners}+ runners\n")
    print(f"  {'#':<3}{'strategy':<42}{'ROI':>9}{'95% CI':>22}")
    for i, (key, label) in enumerate(STRATEGIES, 1):
        lo, hi = bootstrap_ci(race_pnl[key])
        print(f"  {i:<3}{label:<42}{roi(key):>8.2f}%   [{lo:>7.2f}, {hi:>7.2f}]")
    print(f"\n  A. REALISABLE     2 - 1   vs the best standard offer that existed"
          f"      {roi('best') - roi('standard'):>+7.2f}pp   <-- main result")
    lo, hi = gap_ci(race_pairs)
    print(f"     95% CI on gain A, races resampled together: [{lo:+.2f}, {hi:+.2f}]pp")
    print(f"  B. SAME PRICE     2 - 4   vs the same book at real standard terms"
          f"     {roi('best') - roi('best_at_std_terms'):>+7.2f}pp")
    print(f"  C. DECOMPOSITION  2 - 3   vs the same book at 4 places / its own 1/5"
          f" {roi('best') - roi('best_at_standard'):>+7.2f}pp   <-- not a placeable bet")
    print("\n  Both row 1 and row 2 are LOSING bets. The result is that extra places are worth")
    print("  materially more than standard terms -- not that backing them all makes money.\n")


if __name__ == "__main__":
    main()
