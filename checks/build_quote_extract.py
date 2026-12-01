"""One expensive pass over the racecard archive -> one compact quote table.

    python checks/build_quote_extract.py            # builds data/processed/quotes_bfh.csv.gz
    python checks/build_quote_extract.py --force    # rebuild even if the cache looks current

WHY THIS EXISTS
===============
`part1_extra_places/promo_backtest.py` and the earlier opportunity scan each re-read all 1,220 daily racecard files, decode
408,628 runners and throw almost all of it away -- the big-field-handicap population is about
3,100 races. Every follow-up question ("what if we fix the bookmaker panel?", "does the decay
survive?") therefore costs a full re-read, which is slow enough to discourage asking.

This writes the qualifying population out once, at the quote level: one row per
(race, runner, bookmaker). Downstream scripts read a single file in a couple of seconds.

It deliberately stores RAW quotes and does no settling, no selection and no filtering beyond
the population definition. That is design commitment (1) from the data-acquisition plan --
store raw, parse later -- applied one level down: a selection rule baked in here would silently
become the only version anyone could analyse.

POPULATION
==========
A race qualifies when it has a standard each-way market -- `field_size >= --min-runners`
(default 5) and `standard_terms()` defined for it -- AND it has settlement. Decided 11 Aug 2026;
the previous rule counted declared runners minus those flagged `jockey == "NON-RUNNER"`, which
over-counts by ~7% and admitted 397 races with real fields as small as nine. Both counts are
written out (`n_runners` is the old flag count, `field_size` the new one) so the change stays
auditable.

COLUMNS
=======
    race_id, date, course, region, n_runners, field_size, handicap, bucket, std_places,
    std_denom, source, horse_id, position, bookmaker, decimal, places, denom

`source` is "api" or "scrape" -- WHICH settlement source supplied the positions. It is a real
covariate, not bookkeeping: the two fail differently (the scrape drops 8.6% of 2023 runners on
horse-name matching, the API almost none), so any comparison whose groups have different source
mixes has a bias gradient running through it. See PRE_REGISTRATION_2026-08-11.md §4.

`position` is -1 for a non-finisher (PU/F/UR/...), which is distinct from a missing runner:
runners absent from the settlement source are dropped with a count, not defaulted.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eachway.promo_terms import (  # noqa: E402
    field_bucket,
    has_each_way_market,
    is_handicap,
    parse_position,
    parse_quotes,
    runner_count,
    standard_terms,
)
from eachway.results_merge import load_positions, load_source_map  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CARDS = ROOT / "data" / "live" / "racecards_pro"
OUT = ROOT / "data" / "processed" / "quotes_bfh.csv.gz"

FIELDS = [
    "race_id", "date", "course", "region", "n_runners", "field_size", "handicap", "bucket",
    "std_places", "std_denom", "source", "horse_id", "position", "bookmaker", "decimal",
    "places", "denom",
]


def build(min_runners: int = 5, out: Path = OUT, verbose: bool = True) -> dict:
    positions = load_positions(verbose=verbose)
    sources = load_source_map(verbose=verbose)
    t0 = time.time()
    stats = Counter()
    out.parent.mkdir(parents=True, exist_ok=True)

    with gzip.open(out, "wt", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(FIELDS)
        for fp in sorted(CARDS.glob("*.json.gz")):
            date = fp.name[:10]             # fp.stem still ends in ".json"
            stats["files"] += 1
            with gzip.open(fp, "rt") as g:
                cards = json.load(g).get("racecards", [])
            for race in cards:
                ok, runners = has_each_way_market(race, min_runners)
                if not ok:
                    continue
                stats["races_qualifying"] += 1
                pos_map = positions.get(race.get("race_id"))
                if not pos_map:
                    stats["races_no_settlement"] += 1
                    continue
                stats["races_kept"] += 1
                rid = race.get("race_id")
                course = (race.get("course") or "").replace(",", " ")
                region = race.get("region") or ""
                n = len(runners)   # kept for the audit trail; see live_runners
                fsz = runner_count(race) or -1
                hcap = is_handicap(race)
                try:
                    std_pl, std_dn = standard_terms(fsz, hcap)
                except ValueError:
                    stats["races_no_ew_market"] += 1
                    continue
                bucket = field_bucket(fsz)
                src = sources.get(rid, "?")
                for r in runners:
                    hid = r.get("horse_id")
                    if hid not in pos_map:
                        stats["runners_unsettled"] += 1
                        continue
                    quotes = parse_quotes(r.get("odds"))
                    if not quotes:
                        stats["runners_no_quotes"] += 1
                        continue
                    pos = parse_position(pos_map.get(hid))
                    stats["runners_kept"] += 1
                    for q in quotes:
                        stats["quotes"] += 1
                        w.writerow([
                            rid, date, course, region, n, fsz, int(hcap), bucket,
                            std_pl, std_dn, src, hid,
                            -1 if pos is None else pos,
                            q.bookmaker, f"{q.decimal:.4f}", q.places, f"{q.denom:g}",
                        ])

    stats["seconds"] = round(time.time() - t0, 1)
    if verbose:
        print(f"\nwrote {out}  ({out.stat().st_size/1e6:.1f} MB)")
        for k in ("files", "races_qualifying", "races_no_ew_market", "races_no_settlement",
                  "races_kept",
                  "runners_kept", "runners_unsettled", "runners_no_quotes", "quotes", "seconds"):
            print(f"  {k:22s} {stats[k]:,}")
    return dict(stats)


def load_extract(path: Path = OUT):
    """Read the extract, building it first if absent. Returns a pandas DataFrame."""
    import pandas as pd
    if not path.exists():
        build(out=path)
    return pd.read_csv(path, dtype={"race_id": str, "horse_id": str, "date": str})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-runners", type=int, default=5)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if OUT.exists() and not args.force:
        print(f"{OUT} exists; pass --force to rebuild")
        return
    build(min_runners=args.min_runners)


if __name__ == "__main__":
    main()
