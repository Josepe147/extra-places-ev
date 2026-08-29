"""How many bets are settled as LOSERS only because the runner is missing from settlement?

    python checks/unsettled_runners.py

WHAT THIS CHECKS
================
`part1_extra_places/promo_backtest.py` settles a runner with

    pos = positions.get(hid)
    o = settle_runner(quotes, pos, hid, std_pl, std_dn)

and `settle_each_way` treats `position is None` as a non-finisher, which loses both legs. But
`positions.get(hid)` returns None in two entirely different situations:

  * the horse ran and failed to complete (PU, F, UR, ...) -- a genuine losing bet;
  * the horse is **absent from the settlement source** -- no information at all.

The second is silently converted into the first. That is the project's recurring failure mode
in a single line of code: two populations reported as one number. It biases realised ROI
DOWNWARD, because a bet with an unknown outcome is booked at the worst possible outcome.

It matters more than its size suggests because the two settlement sources fail differently.
The irishracing scrape joins on normalised horse name and drops what it cannot match; the
Racing API keys on its own horse_id and does not. So the loss rate is a function of WHICH
SOURCE covers the year -- which means the bias is time-varying, and any year-on-year trend
inherits it.

This script separates the populations, sizes the bias, and shows how it is distributed over
time. It does not patch `part1_extra_places/promo_backtest.py`: which of "drop" or "settle as a loser" is correct
depends on whether the missing runners are genuine runners lost by the name join or withdrawn
horses that kept their prices, and that is a judgement call to be recorded, not made silently.
"""
from __future__ import annotations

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


def main() -> None:
    positions = load_positions(verbose=True)
    by_year = defaultdict(Counter)
    pnl = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    sample = []

    for fp in sorted(CARDS.glob("*.json.gz")):
        date, year = fp.stem, fp.stem[:4]
        with gzip.open(fp, "rt") as fh:
            cards = json.load(fh).get("racecards", [])
        for race in cards:
            ok, runners = is_big_field_handicap(race, 16)
            if not ok:
                continue
            pos_map = positions.get(race.get("race_id"))
            if not pos_map:
                continue
            std_pl, std_dn = standard_terms(runner_count(race), True)
            for r in runners:
                hid = r.get("horse_id")
                quotes = parse_quotes(r.get("odds"))
                if not quotes:
                    by_year[year]["no_quotes"] += 1
                    continue
                present = hid in pos_map
                grp = "settled" if present else "MISSING"
                by_year[year][grp] += 1
                o = settle_runner(quotes, pos_map.get(hid), hid, std_pl, std_dn)
                for strat in ("standard", "best", "best_at_standard"):
                    v = getattr(o, strat)
                    if v is not None:
                        pnl[grp][strat][0] += v - 1.0
                        pnl[grp][strat][1] += 1.0
                if not present and len(sample) < 8:
                    sample.append((date, race.get("course"), r.get("horse"),
                                   len(quotes), max(q.places for q in quotes)))
                if present and pos_map.get(hid) is None:
                    by_year[year]["settled_nonfinisher"] += 1

    years = sorted(by_year)
    print("\n" + "=" * 74)
    print("RUNNERS WITH QUOTES, BY WHETHER SETTLEMENT KNOWS THEM")
    print("=" * 74)
    print(f"  {'year':6s} {'settled':>9s} {'MISSING':>9s} {'missing%':>9s} "
          f"{'of which real non-finishers':>29s}")
    for y in years:
        c = by_year[y]
        tot = c["settled"] + c["MISSING"]
        print(f"  {y:6s} {c['settled']:9,} {c['MISSING']:9,} "
              f"{100*c['MISSING']/max(tot,1):8.1f}% {c['settled_nonfinisher']:29,}")
    tot_s = sum(by_year[y]["settled"] for y in years)
    tot_m = sum(by_year[y]["MISSING"] for y in years)
    print(f"  {'ALL':6s} {tot_s:9,} {tot_m:9,} {100*tot_m/max(tot_s+tot_m,1):8.1f}%")

    print("\n  Settlement source by window: irishracing scrape to 2025-08-05, Racing API after.")
    print("  A jump between 2025 and 2026 is the join method changing, not the sport.")

    print("\n" + "=" * 74)
    print("WHAT THE MISSING RUNNERS COST  (they are all booked at -100%)")
    print("=" * 74)
    print(f"  {'strategy':24s} {'settled only':>14s} {'as published':>14s} {'bias':>9s}")
    for strat in ("standard", "best_at_standard", "best"):
        s, m = pnl["settled"][strat], pnl["MISSING"][strat]
        clean = 100 * s[0] / s[1] if s[1] else float("nan")
        both = 100 * (s[0] + m[0]) / (s[1] + m[1]) if (s[1] + m[1]) else float("nan")
        print(f"  {strat:24s} {clean:+13.2f}% {both:+13.2f}% {both-clean:+8.2f}pp")
    eff_clean = (100 * pnl["settled"]["best"][0] / pnl["settled"]["best"][1]
                 - 100 * pnl["settled"]["best_at_standard"][0] / pnl["settled"]["best_at_standard"][1])
    sb = pnl["settled"]["best"]
    mb = pnl["MISSING"]["best"]
    sr = pnl["settled"]["best_at_standard"]
    mr = pnl["MISSING"]["best_at_standard"]
    eff_pub = (100 * (sb[0] + mb[0]) / (sb[1] + mb[1])
               - 100 * (sr[0] + mr[0]) / (sr[1] + mr[1]))
    print(f"\n  place-count effect  settled only {eff_clean:+.2f}pp   "
          f"as published {eff_pub:+.2f}pp   bias {eff_pub-eff_clean:+.2f}pp")
    print("  The EFFECT is a difference of two equally-biased quantities, so it largely")
    print("  survives. The LEVELS do not, and the levels are what gets quoted as ROI.")

    print("\n  examples of missing runners (date, course, horse, #books, max places):")
    for s in sample:
        print("   ", s)


if __name__ == "__main__":
    main()
