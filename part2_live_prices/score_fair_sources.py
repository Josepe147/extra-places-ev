"""Which fair-price source actually predicts winners? Score them all against settled results.

    python part2_live_prices/score_fair_sources.py                # build snapshots if needed, then score
    python part2_live_prices/score_fair_sources.py --rebuild      # force a rebuild of the snapshot file

WHY THIS EXISTS
===============
`eachway/fair_price_v2.py` makes three claims. This script is where they came from, and
re-running it is how you check they still hold as more days accumulate. The whole point is that
the grading is done on OUTCOMES, not on strategy profit -- so no choice made here can have been
fitted to the P&L it later produces.

WHAT IT DOES
============
1. Replays `data/live/odds_recorder/changes/*.csv` -- a change log, not a state log -- into full
   book states at five fixed points before the off (T-60, T-30, T-15, T-5, T-1 min). Writes
   `data/live/odds_recorder/snapshots.csv.gz`.
2. Joins to `data/live/results/*.json.gz` for the winner of each race.
3. For each candidate fair-price source and each de-overround method, computes the win probability
   of the actual winner and accumulates log loss. Lower is better.

⚠ Log loss on the winner is nearly blind to longshot corruption, and that is the point of the
result rather than a flaw in it: a garbage price on a 100/1 shot barely moves the winner's
probability. The overround diagnostic at the bottom is what catches that, and it is the reason
`fair_price_v2` gates on the book summing sensibly rather than on any accuracy score.

⚠ At ~100 races NOTHING here is separable. Report the ordering as suggestive and the overround
bands as the finding.
"""
from __future__ import annotations

import argparse
import collections
import csv
import gzip
import itertools
import json
import math
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGES = ROOT / "data" / "live" / "odds_recorder" / "changes"
SNAPS = ROOT / "data" / "live" / "odds_recorder" / "snapshots.csv.gz"
RESULTS = ROOT / "data" / "live" / "results"
WINDOWS = [3600, 1800, 900, 300, 60]
EXCH = ["Betfair Exchange", "Smarkets", "Matchbook"]
NOT_A_BOOK = set(EXCH) | {"SmarketsSBK"}


def build_snapshots() -> None:
    """Replay the change log into full states at each target time before the off."""
    SNAPS.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(SNAPS, "wt", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["race_id", "window", "secs_to_off", "course", "off_dt", "race_class", "pattern",
                    "prize", "field_size", "is_handicap", "horse_id", "horse", "bookmaker",
                    "decimal", "ew_places", "ew_denom"])
        nrace = nrow = 0
        for f in sorted(CHANGES.glob("*.csv")):
            per_race = collections.defaultdict(list)
            with open(f, newline="", encoding="utf-8", errors="replace") as src:
                for r in csv.DictReader(src):
                    per_race[r["race_id"]].append(r)
            for rid, rr in per_race.items():
                rr.sort(key=lambda r: r["observed_at"])
                state, horses, snaps, meta = {}, {}, {}, rr[0]
                for _, grp in itertools.groupby(rr, key=lambda r: r["observed_at"]):
                    grp = list(grp)
                    for r in grp:
                        horses[r["horse_id"]] = r["horse"]
                        try:
                            d = float(r["decimal"])
                        except (TypeError, ValueError):
                            d = None
                        state[(r["horse_id"], r["bookmaker"])] = (
                            None if not d or d <= 1 else (d, r["ew_places"], r["ew_denom"]))
                    try:
                        s = float(grp[0]["secs_to_off"])
                    except (TypeError, ValueError):
                        continue
                    for t in WINDOWS:                 # keep the LAST poll at or before each target
                        if s >= t:
                            snaps[t] = (s, dict(state))
                if not snaps:
                    continue
                nrace += 1
                for t, (s, stt) in snaps.items():
                    for (h, bk), v in stt.items():
                        if v is None:
                            continue
                        w.writerow([rid, t, int(s), meta["course"], meta["off_dt"], meta["race_class"],
                                    meta["pattern"], meta["prize"], meta["field_size"],
                                    meta["is_handicap"], h, horses.get(h, ""), bk, v[0], v[1], v[2]])
                        nrow += 1
    print(f"snapshots: {nrace} races, {nrow:,} rows -> {SNAPS}")


def load_winners() -> dict:
    """race_id -> {horse_id: finishing position or None for a non-finisher}."""
    out = {}
    for f in sorted(RESULTS.glob("*.json.gz")):
        d = json.load(gzip.open(f, "rt"))
        races = d["results"] if isinstance(d, dict) and "results" in d else d
        for r in races:
            m = {}
            for ru in (r.get("runners") or []):
                p = str(ru.get("position") or "").strip()
                m[ru.get("horse_id")] = int(p) if p.isdigit() else None
            out[r.get("race_id")] = m
    return out


def normalise(prices, method):
    raw = [1.0 / p for p in prices]
    if method == "proportional":
        s = sum(raw)
        return [r / s for r in raw]
    lo, hi = 0.5, 3.0
    for _ in range(80):
        a = (lo + hi) / 2
        if sum(r ** a for r in raw) > 1.0:
            lo = a
        else:
            hi = a
    a = (lo + hi) / 2
    s = sum(r ** a for r in raw)
    return [(r ** a) / s for r in raw]


SOURCES = {
    "Betfair only":   lambda bk: bk.get("Betfair Exchange"),
    "Smarkets only":  lambda bk: bk.get("Smarkets"),
    "Matchbook only": lambda bk: bk.get("Matchbook"),
    "median of 3 ex": lambda bk: (st.median([bk[e] for e in EXCH if e in bk])
                                  if sum(e in bk for e in EXCH) >= 2 else None),
    "mean of 3 ex":   lambda bk: (st.mean([bk[e] for e in EXCH if e in bk])
                                  if sum(e in bk for e in EXCH) >= 2 else None),
    "shortest of 3":  lambda bk: (min([bk[e] for e in EXCH if e in bk])
                                  if sum(e in bk for e in EXCH) >= 2 else None),
    "book consensus": lambda bk: (st.median([v for b, v in bk.items() if b not in NOT_A_BOOK])
                                  if sum(1 for b in bk if b not in NOT_A_BOOK) >= 8 else None),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    a = ap.parse_args()
    if a.rebuild or not SNAPS.exists():
        build_snapshots()
    winners = load_winners()
    data = collections.defaultdict(lambda: collections.defaultdict(dict))
    with gzip.open(SNAPS, "rt", encoding="utf-8", errors="replace") as fh:
        for r in csv.DictReader(fh):
            try:
                p = float(r["decimal"])
            except (TypeError, ValueError):
                continue
            if p > 1:
                data[(r["race_id"], r["window"])][r["horse_id"]][r["bookmaker"]] = p

    score = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0.0]))
    for (rid, win), horses in data.items():
        truth = winners.get(rid)
        if not truth:
            continue
        hs = [h for h in horses if h in truth]
        won = [h for h in hs if truth[h] == 1]
        if len(hs) < 5 or len(won) != 1:
            continue
        for name, fn in SOURCES.items():
            prices, ok = [], True
            for h in hs:
                v = fn(horses[h])
                if v is None:
                    ok = False
                    break
                prices.append(v)
            if not ok:
                continue
            for nm in ("proportional", "power"):
                q = normalise(prices, nm)
                cell = score[(name, nm)][win]
                cell[0] += 1
                cell[1] += -math.log(max(q[hs.index(won[0])], 1e-9))

    print("\nLOG LOSS on the winner -- lower is better. Nothing here is separable at n~100.")
    print(f"{'source':<16}{'de-overround':<15}" + "".join(f"{'T-'+str(w//60)+'m':>10}" for w in WINDOWS) + "     n")
    for (name, nm), d in sorted(score.items()):
        row = "".join((f"{d[str(w)][1]/d[str(w)][0]:>10.4f}" if d.get(str(w), [0])[0] else f"{'-':>10}")
                      for w in WINDOWS)
        print(f"{name:<16}{nm:<15}{row}   {d.get('900',[0])[0]:>5}")

    print("\nOVERROUND DIAGNOSTIC at T-15min -- this is the finding that matters.")
    bands = [(0, 1.05, "<= 1.05 clean"), (1.05, 1.15, "1.05-1.15"),
             (1.15, 1.40, "1.15-1.40"), (1.40, 99, "> 1.40 bloated")]
    recs = []
    for (rid, win), horses in data.items():
        if win != "900":
            continue
        truth = winners.get(rid)
        if not truth:
            continue
        hs = [h for h in horses if h in truth]
        if len(hs) < 5:
            continue
        bf = [horses[h].get("Betfair Exchange") for h in hs]
        peer = []
        for h in hs:
            o = [horses[h][e] for e in EXCH[1:] if e in horses[h]]
            peer.append(st.median(o) if o else None)
        if any(v is None for v in bf) or any(v is None for v in peer):
            continue
        recs.append((sum(1 / v for v in bf), max(p / b for b, p in zip(bf, peer))))
    print(f"  {'Betfair overround':<20}{'n':>5}{'median worst runner':>22}{'some runner >2x off':>22}")
    for lo, hi, lab in bands:
        s = [r for r in recs if lo <= r[0] < hi]
        if not s:
            continue
        far = sum(1 for r in s if r[1] > 2)
        print(f"  {lab:<20}{len(s):>5}{st.median([r[1] for r in s]):>21.2f}x{100*far/len(s):>21.0f}%")


if __name__ == "__main__":
    main()
