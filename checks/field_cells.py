"""Where is the promotion, and where is it worth anything? Every cell, including the bad ones.

    python checks/field_cells.py

WHY EVERY CELL GETS PRINTED
===========================
Part 2 analysed 16+ runner handicaps only: 1,437 races out of an archive of 39,987. That was
never a measured choice -- `standard_terms()` implemented the 16+ rule and raised for
everything else, so a missing branch became the sample definition. With the full UK terms table
written the population is **13,165 settled races and 134,621 bets**, about nine times larger.

The risk that comes with it is obvious and worth naming: ten cells, a selection rule in each,
and one will look profitable from noise alone. That is how the project's own banned +26% figure
came about -- a slice chosen after seeing the returns. So this script is built to make that
hard rather than to avoid the data:

  * **The cells are pre-registered**, in `promo_terms.field_bucket`, not chosen here.
  * **Every cell is printed**, including the losers. A table with only the good rows in it is
    not evidence; it is a filter applied to noise.
  * **Availability is computed separately from returns.** "Does the promotion exist here?" uses
    only the offers and no outcomes, so it cannot be accused of chasing P&L -- and it is what
    justified extending past 16 runners in the first place.
  * **2026 is held out.** Cells are read on 2023-2025 and the same numbers reported for 2026,
    so an effect that only exists in-sample is visible as such rather than pooled away.

THE THREE BASELINES, AGAIN
==========================
As in `part1_extra_places/promo_backtest.py`, "what were the extra places worth" needs a stated comparison:

  REALISABLE   most places available  vs  the best STANDARD-TERMS offer that existed
  SAME PRICE   most places available  vs  the same book at that field size's standard terms

Standard terms now vary by cell (5-7 -> 2 @ 1/4, 8-11 -> 3 @ 1/5, 12-15 handicap -> 3 @ 1/4,
16+ handicap -> 4 @ 1/4, non-handicaps 8+ -> 3 @ 1/5), which is precisely why the old
single-branch version could not do this.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checks.build_quote_extract import OUT as EXTRACT  # noqa: E402
from checks.build_quote_extract import load_extract

HOLDOUT_YEAR = "2026"


def settle(dec, denom, places, pos):
    """Vectorised one-unit each-way return. pos == -1 is a non-finisher."""
    finished = pos > 0
    return (0.5 * dec * (finished & (pos == 1))
            + 0.5 * ((dec - 1.0) / denom + 1.0) * (finished & (pos <= places)))


def pick(df: pd.DataFrame) -> pd.DataFrame:
    """Per runner: the most-places quote, and the best quote at THIS RACE's standard terms."""
    key = ["race_id", "horse_id"]
    most = (df.sort_values(["places", "decimal"], ascending=[False, False])
              .groupby(key, sort=False).head(1).set_index(key))
    std = df[(df["places"] == df["std_places"]) & (df["denom"] == df["std_denom"])]
    std = (std.sort_values("decimal", ascending=False)
              .groupby(key, sort=False).head(1).set_index(key))
    out = most[["year", "bucket", "handicap", "source", "position", "decimal", "denom",
                "places", "std_places", "std_denom"]].copy()
    out.columns = ["year", "bucket", "handicap", "source", "position", "best_dec", "best_dn",
                   "best_pl", "std_pl", "std_dn"]
    out["std_dec"] = std["decimal"]
    out["race_id"] = out.index.get_level_values(0)
    return out


def pnl(p: pd.DataFrame):
    """Per-bet P&L under each strategy."""
    best = settle(p["best_dec"].to_numpy(), p["best_dn"].to_numpy(),
                  p["best_pl"].to_numpy(), p["position"].to_numpy()) - 1.0
    same = settle(p["best_dec"].to_numpy(), p["std_dn"].to_numpy(),
                  np.minimum(p["best_pl"].to_numpy(), p["std_pl"].to_numpy()),
                  p["position"].to_numpy()) - 1.0
    has = p["std_dec"].notna().to_numpy()
    stdret = np.full(len(p), np.nan)
    stdret[has] = settle(p["std_dec"].to_numpy()[has], p["std_dn"].to_numpy()[has],
                         p["std_pl"].to_numpy()[has], p["position"].to_numpy()[has]) - 1.0
    return best, same, stdret


def diff_ci(race, a, b, n_boot=2000, seed=12345):
    """Race-clustered bootstrap CI on mean(a) - mean(b), over rows where both exist."""
    ok = ~(np.isnan(a) | np.isnan(b))
    if ok.sum() < 50:
        return float("nan"), float("nan"), float("nan")
    r, a, b = race[ok], a[ok], b[ok]
    codes, _ = pd.factorize(r)
    k = codes.max() + 1
    sa = np.bincount(codes, weights=a, minlength=k)
    sb = np.bincount(codes, weights=b, minlength=k)
    c = np.bincount(codes, minlength=k).astype(float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, k, size=(n_boot, k))
    tot = np.maximum(c[idx].sum(axis=1), 1e-9)
    d = 100 * (sa[idx].sum(axis=1) / tot - sb[idx].sum(axis=1) / tot)
    point = 100 * (sa.sum() / c.sum() - sb.sum() / c.sum())
    return point, float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))


def report(p: pd.DataFrame, title: str) -> None:
    best, same, stdret = pnl(p)
    p = p.assign(_best=best, _same=same, _std=stdret)
    print("\n" + "=" * 96)
    print(title)
    print("=" * 96)
    print(f"  {'cell':16s} {'races':>7s} {'bets':>8s} {'promo':>7s} {'scrape':>7s} "
          f"{'most pl':>9s} {'std offer':>10s} {'REALISABLE':>11s} {'95% CI':>18s}")
    for (b, h), g in p.groupby(["bucket", "handicap"], sort=True):
        cell = f"{b} {'hcap' if h else 'non-h'}"
        avail = 100 * (g["best_pl"] > g["std_pl"]).mean()
        pt, lo, hi = diff_ci(g["race_id"].to_numpy(), g["_best"].to_numpy(),
                             g["_std"].to_numpy())
        std_roi = 100 * np.nanmean(g["_std"])
        scr = 100 * (g["source"] == "scrape").mean()
        print(f"  {cell:16s} {g['race_id'].nunique():7,} {len(g):8,} {avail:6.1f}% "
              f"{scr:6.1f}% {100*g['_best'].mean():+8.2f}% {std_roi:+9.2f}% {pt:+10.2f}pp "
              f"[{lo:+7.2f},{hi:+7.2f}]")
    pt, lo, hi = diff_ci(p["race_id"].to_numpy(), p["_best"].to_numpy(), p["_std"].to_numpy())
    print(f"  {'ALL':16s} {p['race_id'].nunique():7,} {len(p):8,} "
          f"{100*(p['best_pl']>p['std_pl']).mean():6.1f}% "
          f"{100*(p['source']=='scrape').mean():6.1f}% "
          f"{100*p['_best'].mean():+8.2f}% {100*np.nanmean(p['_std']):+9.2f}% "
          f"{pt:+10.2f}pp [{lo:+7.2f},{hi:+7.2f}]")
    print("  'scrape' = share of bets settled by the irishracing scrape rather than the API.")
    print("  ⚠ If that column varies a lot across cells, the cells are not comparable without")
    print("     saying so -- the two sources fail differently. PRE_REGISTRATION §4.")


def main() -> None:
    if not EXTRACT.exists():
        print(f"missing {EXTRACT}; run checks/build_quote_extract.py first")
        return
    df = load_extract()
    df["year"] = df["date"].str[:4]
    print(f"population: {df['race_id'].nunique():,} settled races, "
          f"{df.groupby(['race_id','horse_id']).ngroups:,} runners, {len(df):,} quotes")
    print("cells are pre-registered in promo_terms.field_bucket; every cell is printed,")
    print("including the losing ones. 'promo' uses offers only and no outcomes.")

    p = pick(df)
    report(p[p["year"] < HOLDOUT_YEAR], "IN SAMPLE  (2023-2025)   value vs the best "
                                        "standard-terms offer available")
    report(p[p["year"] == HOLDOUT_YEAR], f"HELD OUT   ({HOLDOUT_YEAR})          same "
                                         f"measurement, never used to choose anything")

    # PRE_REGISTRATION §4: the primary table, recomputed WITHIN each settlement source.
    # Committed to before the small-field scrape landed. If the two disagree by more than the
    # intervals allow, the pooled number does not get quoted without that stated.
    for src in ("scrape", "api"):
        sub = p[p["source"] == src]
        if len(sub) > 500:
            report(sub, f"SOURCE = {src.upper()}   (pre-registered split -- do the two agree?)")
        else:
            print(f"\n  source={src}: only {len(sub):,} bets, too few to split. Not reported.")


if __name__ == "__main__":
    main()
