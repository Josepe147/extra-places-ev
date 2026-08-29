"""Is the "16+ runner handicap" population actually 16+ runners?

    python checks/field_size_check.py

THE PROBLEM
===========
Every number in Part 2 is restricted to big-field handicaps, because 4 places at 1/4 is the
industry standard only at 16 or more runners. `standard_terms()` enforces that and raises
otherwise -- a deliberate refusal to guess. But the count it is handed comes from

    runners = [r for r in race["runners"] if r["jockey"].upper() != "NON-RUNNER"]

and that flag under-detects withdrawals. Checked against the settlement record, 13,960 races:

    archive `field_size`            == n runners settled   93.5%   (137,589 vs 137,526)
    live count from the jockey flag == n runners settled   55.9%   (148,030)

⚠ These figures were quoted as "94.9% / 58.4% over 10,908 races" until 11 Aug 2026, in five
places, produced by no code at all. `which_count_matches_settlement()` below now computes them.
⚠ Both counts come from the same vendor, so this is a consistency check, not an independent
validation -- see that function's docstring. The jockey flag overstates the field by about 7%. So some races in the population had fewer
than sixteen runners at the off, and for those the "standard terms" baseline is not the
standard -- UK terms for a 12-15 runner handicap are 3 places, not 4.

WHICH WAY DOES THE ERROR PUSH?
==============================
Calling a 15-runner race "standard 4 places" treats an offer that was ALREADY promotional as
the baseline, which *understates* the measured place-count effect. So the direction is
conservative -- but conservative in an unquantified amount is still unquantified, and the same
misclassification puts races in the sample that the restriction says are out.

WHAT THIS SCRIPT DOES
=====================
Recomputes the headline on three populations: as published (jockey-flag count), on `field_size`,
and on races where the two agree. If the headline moves, the restriction has to be restated. If
it does not, that is worth knowing too, and cheap to establish.

⚠ It does NOT rewrite `part1_extra_places/promo_backtest.py`. Which count is authoritative is a judgement -- the
evidence here is strong but it rests on the API's results being complete -- and the project's
rule is that a reversal gets recorded as a reversal, not applied quietly.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checks.build_quote_extract import OUT as EXTRACT  # noqa: E402
from checks.build_quote_extract import load_extract
from checks.panel_audit import pick, roi_table  # noqa: E402


def which_count_matches_settlement() -> None:
    """Recompute the 94.9%-vs-58.4% claim, because it was PROSE and never had a code path.

    ⚠ Caught by adversarial review, 10 Aug 2026. The figures "94.9% vs 58.4% over 10,908 races"
    appeared in four docstrings and the README and were produced by nothing. That is the exact
    failure this project already has a memo about: a number quoted consistently across documents
    because they were all copying one source, not because any of them could regenerate it.
    Recomputing gives 93.5% vs 55.9% over 13,960 races -- same direction, same magnitude, every
    printed digit wrong.

    ⚠ It also is NOT an independent validation, and the earlier wording implied it was.
    `field_size` and `/v1/results` come from the same vendor, so this is a within-vendor
    consistency check. The independent comparison is irishracing's own parsed field size, which
    agrees with `field_size` on 829 of 1,028 scraped races (80.6%).

    ⚠ And the answer depends on what "has a result" means: counting only runners with a NUMERIC
    position, `field_size` matches just 71.5%, because non-completers are runners too. The
    figure below counts runners PRESENT IN THE SETTLEMENT RECORD, which is the right population
    for a settlement join.
    """
    import gzip
    import json

    from eachway.promo_terms import live_runners, runner_count
    from eachway.results_merge import load_positions

    positions = load_positions()
    cards = Path(__file__).resolve().parents[1] / "data" / "live" / "racecards_pro"
    n = fs_hit = flag_hit = 0
    fs_tot = flag_tot = res_tot = 0
    for fp in sorted(cards.glob("*.json.gz")):
        with gzip.open(fp, "rt") as fh:
            for race in json.load(fh).get("racecards", []):
                pos = positions.get(race.get("race_id"))
                if not pos:
                    continue
                fsz = runner_count(race)
                if fsz is None:
                    continue
                flag = len(live_runners(race))
                n += 1
                fs_hit += (fsz == len(pos))
                flag_hit += (flag == len(pos))
                fs_tot += fsz
                flag_tot += flag
                res_tot += len(pos)
    print("=" * 74)
    print("WHICH RUNNER COUNT MATCHES THE SETTLEMENT RECORD?  (now reproducible)")
    print("=" * 74)
    print(f"  races compared                     {n:,}")
    print(f"  archive field_size  == n settled   {fs_hit:,}  ({100*fs_hit/max(n,1):.1f}%)"
          f"   totals {fs_tot:,} vs {res_tot:,}")
    print(f"  jockey-flag count   == n settled   {flag_hit:,}  ({100*flag_hit/max(n,1):.1f}%)"
          f"   totals {flag_tot:,}")
    print("  ⚠ within-vendor consistency check, NOT independent validation -- both numbers come")
    print("     from the same provider. Independent: irishracing's parsed field size agrees with")
    print("     field_size on 829 of 1,028 scraped races (80.6%).\n")


def main() -> None:
    if not EXTRACT.exists():
        print(f"missing {EXTRACT}; run checks/build_quote_extract.py first")
        return
    which_count_matches_settlement()
    df = load_extract()
    df["year"] = df["date"].str[:4]
    df = df[df["field_size"] >= 16]   # the original 16+ population, which this check is about

    races = df.groupby("race_id").agg(n_runners=("n_runners", "first"),
                                      field_size=("field_size", "first"),
                                      year=("year", "first"))
    races["gap"] = races["n_runners"] - races["field_size"]
    ok = races["field_size"] > 0

    print("=" * 74)
    print("HOW OFTEN DO THE TWO RUNNER COUNTS AGREE, ON THIS POPULATION?")
    print("=" * 74)
    print(f"  races                                  {len(races):,}")
    print(f"  with a usable archive field_size       {int(ok.sum()):,}")
    print(f"  jockey-flag count == field_size        {int((races['gap'] == 0).sum()):,} "
          f"({100*(races['gap'] == 0).mean():.1f}%)")
    print(f"  jockey-flag count  > field_size        {int((races['gap'] > 0).sum()):,}")
    print(f"  jockey-flag count  < field_size        {int((races['gap'] < 0).sum()):,}")
    print("\n  gap distribution: ")
    print("   ", races["gap"].clip(-2, 6).value_counts().sort_index().to_dict())

    below = races[ok & (races["field_size"] < 16)]
    print(f"\n  ⚠ races admitted as '16+' whose field_size is BELOW 16: {len(below):,} "
          f"({100*len(below)/max(int(ok.sum()),1):.1f}%)")
    if len(below):
        print("     by year: ", below["year"].value_counts().sort_index().to_dict())
        print("     their field sizes: ",
              below["field_size"].value_counts().sort_index().to_dict())

    print("\n" + "=" * 74)
    print("DOES THE HEADLINE MOVE?")
    print("=" * 74)
    pops = {
        "as published (jockey-flag count)": df,
        "field_size >= 16": df[df["field_size"] >= 16],
        "both counts >= 16 and equal": df[(df["field_size"] >= 16) &
                                          (df["field_size"] == df["n_runners"])],
    }
    for name, sub in pops.items():
        if not len(sub):
            continue
        t = roi_table(pick(sub))
        r = t.loc["ALL"]
        yrs = [y for y in t.index if y != "ALL"]
        eff = [t.loc[y, "effect_pp"] for y in yrs]
        print(f"\n  {name}")
        print(f"    races {sub['race_id'].nunique():,}   bets {int(r['bets']):,}")
        print(f"    standard {r['standard%']:+.2f}%   most places {r['best%']:+.2f}%   "
              f"rolled back {r['rolled%']:+.2f}%   EFFECT {r['effect_pp']:+.2f}pp")
        print("    by year: " + "  ".join(f"{y} {e:+.2f}pp" for y, e in zip(yrs, eff)) +
              f"   (first-last {eff[0]-eff[-1]:+.2f}pp)")


if __name__ == "__main__":
    main()
