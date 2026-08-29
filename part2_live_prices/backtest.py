"""Strategy 1 on the live recorded price paths. WORK IN PROGRESS -- see README.md.

    python part2_live_prices/backtest.py
    python part2_live_prices/backtest.py --entry 0.05 --book "Bet365"
    python part2_live_prices/backtest.py --fair betfair        # the old single-source method

THE STRATEGY
============
At every snapshot inside the last 30 minutes, any runner whose each-way offer clears the entry
threshold gets 0.5% of the current bankroll staked (0.25% win + 0.25% place -- the split
`offer_ev` already assumes). Cumulative stake on one horse is capped at 2%. If a bet's EV later
falls below the exit threshold WHILE the bookmaker's price is unchanged, it is cashed out at the
bet's fair value; if the price has moved, it rides.

⚠ The exit is priced at FAIR VALUE MINUS A HAIRCUT, not at stake. Selling a bet back at its TRUE
fair value is expectation-neutral -- you swap a random payoff for its mean -- so it buys variance
reduction and nothing else, and every basis point of bookmaker margin is a straight cost. Handing
back the stake would be a free option that no book offers.

The haircut default of 10% is the publicly quoted figure rather than a measured one: the standard
formula is `potential winnings / live odds x (1 - margin)`, and the worked example in circulation
takes a bet worth 26.67 fair and offers about 24. Bookmakers describe this as taking a SECOND
slice -- the cash-out margin sits on top of the margin already in the original price. ⚠ Nobody has
measured what Bet365 actually offers on a promotional each-way bet. Until someone records a few
real quotes, treat 10% as a placeholder and run --cashout-haircut 0 to see the optimistic bound.

⚠ Under the recommended fair price the exit rule NEVER FIRED across 20 bets. The 28 exits seen
under the old single-source method were not a strategy; they were the symptom of 28 entries that
should not have been made.

WHAT IS AND IS NOT ESTABLISHED
==============================
Four days of data. Twenty settled bets across six races. **No profit figure here is
significant** -- clustered by race, every entry threshold's confidence interval includes zero.
Do not read the ROI column as a result. What the method rests on is in `README.md`: the fair
price passes tests the old one fails, and the strategy now bets the population it was designed
for rather than 100/1 shots on standard terms.
"""
from __future__ import annotations

import argparse
import collections
import csv
import itertools
import random
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eachway.fair_price_v2 import (  # noqa: E402
    MAX_OVERROUND,
    MAX_OVERROUND_ALL,
    MIN_EXCHANGES,
    SANITY_EV,
    BookRejected,
    all_source_price,
    consensus_price,
    normalise_power,
    overround,
)
from eachway.fair_value import offer_ev, topk_probabilities  # noqa: E402
from eachway.promo_terms import (  # noqa: E402
    Quote,
    place_decimal,
    settle_each_way,
    standard_terms,
)
from eachway.results_merge import load_positions  # noqa: E402

CHANGES = ROOT / "data" / "live" / "odds_recorder" / "changes"
WINDOW = 1800          # only the last 30 minutes: the strategy does not act before that
N_SIMS = 20000


def snapshots(rows):
    """The change log is a diff stream. Replay it into a full book state per poll."""
    rows.sort(key=lambda r: r["observed_at"])
    state, horses = {}, {}
    for ts, grp in itertools.groupby(rows, key=lambda r: r["observed_at"]):
        grp = list(grp)
        for r in grp:
            horses[r["horse_id"]] = r["horse"]
            try:
                d = float(r["decimal"])
            except (TypeError, ValueError):
                d = None
            state[(r["horse_id"], r["bookmaker"])] = None if not d or d <= 1 else {
                "dec": d, "places": r["ew_places"], "denom": r["ew_denom"]}
        try:
            secs = float(grp[0]["secs_to_off"])
        except (TypeError, ValueError):
            continue
        yield ts, secs, dict(state), dict(horses), grp[0]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", default="Bet365", help="the bookmaker being backed")
    ap.add_argument("--entry", type=float, default=0.10)
    ap.add_argument("--exit", type=float, default=0.02, dest="exit_ev")
    ap.add_argument("--stake", type=float, default=0.005, help="fraction of bankroll per bet")
    ap.add_argument("--horse-cap", type=float, default=0.02)
    ap.add_argument("--bankroll", type=float, default=100.0)
    ap.add_argument("--fair", choices=("allsource", "consensus", "betfair"), default="allsource",
                    help="allsource = median of every source except the book being bet "
                         "(recommended); consensus = the three exchanges; betfair = the old way")
    ap.add_argument("--cashout-haircut", type=float, default=0.10,
                    help="bookmaker margin taken off fair value at cash-out (0.10 = the public figure)")
    ap.add_argument("--no-guards", action="store_true", help="disable the overround guard and EV cap")
    a = ap.parse_args()

    positions = load_positions(verbose=False)
    per_race = collections.defaultdict(list)
    for f in sorted(CHANGES.glob("*.csv")):
        with open(f, newline="", encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh):
                per_race[r["race_id"]].append(r)

    bank = a.bankroll
    bets, rejected = [], collections.Counter()
    for rid in sorted(per_race, key=lambda k: min(x["off_dt"] for x in per_race[k])):
        rows = per_race[rid]
        meta = rows[0]
        n_runners = int(meta["field_size"] or 0)
        if n_runners < 5:
            continue
        try:
            std_places, _ = standard_terms(n_runners, meta["is_handicap"] == "1")
        except ValueError:
            continue
        open_bets, staked = [], collections.defaultdict(float)
        bank_at_race = bank                      # size off the bankroll as it stood pre-race
        for ts, secs, state, horses, _m in snapshots(rows):
            if not (0 < secs <= WINDOW):
                continue
            hids = sorted(horses)
            per_runner = [{b: v["dec"] for (hh, b), v in state.items() if hh == h and v}
                          for h in hids]
            try:
                if a.fair == "allsource":
                    prices = [all_source_price(q, a.book) for q in per_runner]
                    if any(p is None for p in prices):
                        raise BookRejected("fewer than eight other sources")
                elif a.fair == "consensus":
                    prices = [consensus_price(q, MIN_EXCHANGES) for q in per_runner]
                    if any(p is None for p in prices):
                        raise BookRejected("fewer than two exchanges")
                else:
                    prices = [q.get("Betfair Exchange") for q in per_runner]
                    if any(p is None for p in prices):
                        raise BookRejected("no Betfair price")
                if len(prices) < 5:
                    raise BookRejected("fewer than five runners priced")
                # ⚠ The ceiling depends on WHAT is in the book. An all-source book carries
                # bookmaker margin and sums to ~1.24; judging it by the exchange ceiling of 1.10
                # silently rejects every race, which is what happened the first time this ran.
                ceiling = MAX_OVERROUND_ALL if a.fair == "allsource" else MAX_OVERROUND
                if not a.no_guards and overround(prices) > ceiling:
                    raise BookRejected("overround")
            except BookRejected as e:
                rejected[str(e)] += 1
                continue
            win_p = normalise_power(prices)
            max_k = min(max(std_places + 4, 6), len(hids))
            topk = topk_probabilities(win_p, max_k, n_sims=N_SIMS)

            for b in open_bets:                                     # exits first
                if b["closed"]:
                    continue
                i = hids.index(b["horse_id"])
                current = state.get((b["horse_id"], a.book))
                k = min(b["places"], max_k)
                ev = offer_ev(Quote(a.book, b["dec"], b["places"], b["denom"]), win_p[i], topk[i][k - 1])
                if ev < a.exit_ev and current is not None and abs(current["dec"] - b["dec"]) < 1e-9:
                    b["closed"] = True
                    fair = (0.5 * b["dec"] * win_p[i]
                            + 0.5 * place_decimal(b["dec"], b["denom"]) * topk[i][k - 1])
                    b["fair_unit"] = fair * (1.0 - a.cashout_haircut)

            for i, h in enumerate(hids):                            # then entries
                q = state.get((h, a.book))
                if not q or not q["places"] or not q["denom"]:
                    continue
                places, denom = int(float(q["places"])), float(q["denom"])
                k = min(places, max_k)
                ev = offer_ev(Quote(a.book, q["dec"], places, denom), win_p[i], topk[i][k - 1])
                if ev < a.entry:
                    continue
                if not a.no_guards and ev > SANITY_EV:
                    rejected["EV above the sanity rail"] += 1
                    continue
                stake = round(min(a.stake * bank_at_race,
                                  a.horse_cap * bank_at_race - staked[h]), 5)
                if stake <= 0:
                    continue
                staked[h] += stake
                open_bets.append(dict(race_id=rid, horse_id=h, horse=horses[h], dec=q["dec"],
                                      places=places, denom=denom, ev=ev, stake=stake,
                                      closed=False, fair_unit=None, field=n_runners,
                                      course=meta["course"], off=meta["off_dt"],
                                      promo=places > std_places))

        settled = positions.get(rid, {})
        for b in open_bets:
            if b["horse_id"] not in settled:
                b["gross"] = None                    # unknown outcome: drop, do not book a loss
                continue
            pos = settled[b["horse_id"]]
            b["position"] = pos
            b["gross"] = settle_each_way(b["dec"], b["denom"], b["places"], pos)
            realised = b["fair_unit"] if b["closed"] else b["gross"]
            bank += b["stake"] * (realised - 1.0)
        bets += open_bets

    done = [b for b in bets if b.get("gross") is not None]
    if not done:
        print("no settled bets -- check data/live/results/ covers the recorded days")
        return
    staked_total = sum(b["stake"] for b in done)
    placed = sum(1 for b in done if isinstance(b.get("position"), int) and b["position"] <= b["places"])
    roi = 100 * sum(b["stake"] * ((b["fair_unit"] if b["closed"] else b["gross"]) - 1)
                    for b in done) / staked_total

    # Clustered by RACE: the same horse is bet up to four times and runners share a result.
    by_race = collections.defaultdict(list)
    for b in done:
        by_race[b["race_id"]].append(b)
    keys, rng, boot = list(by_race), random.Random(20260821), []
    for _ in range(20000):
        sample = [keys[rng.randrange(len(keys))] for _ in keys]
        w = sum(x["stake"] for k in sample for x in by_race[k])
        boot.append(100 * sum(x["stake"] * ((x["fair_unit"] if x["closed"] else x["gross"]) - 1)
                              for k in sample for x in by_race[k]) / w if w else 0.0)
    boot.sort()

    print(f"\nfair price      : {a.fair}     entry EV >= {100*a.entry:.1f}%     guards "
          f"{'OFF' if a.no_guards else 'on'}")
    print(f"bets settled    : {len(done)}   across {len(by_race)} races   "
          f"({len(bets)-len(done)} unsettled, dropped)")
    print(f"staked          : {staked_total:.2f} of a {a.bankroll:.0f} bankroll")
    print(f"cash-outs fired : {sum(1 for b in done if b['closed'])}"
          f"   (haircut {100*a.cashout_haircut:.0f}%)")
    print(f"promotional     : {sum(1 for b in done if b['promo'])} of {len(done)}")
    print(f"median price    : {st.median([b['dec'] for b in done]):.1f}     runners placed: {placed}")
    print(f"predicted       : {100*sum(b['stake']*b['ev'] for b in done)/staked_total:+.1f}% on stake")
    print(f"actual          : {roi:+.1f}% on stake   "
          f"95% CI clustered by race [{boot[500]:+.0f}%, {boot[19499]:+.0f}%]")
    print(f"final bankroll  : {bank:.2f}")
    if rejected:
        print(f"\nsnapshots rejected: {dict(rejected)}")
    print("\n⚠ Every interval here includes zero. Read the population columns, not the ROI.\n")


if __name__ == "__main__":
    main()
