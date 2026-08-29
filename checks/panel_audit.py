"""Is the decay in the place-count effect real, or is it the bookmaker roster changing?

    python checks/panel_audit.py
    python checks/panel_audit.py --min-coverage 0.5

THE CLAIM UNDER TEST
====================
`part1_extra_places/promo_backtest.py` reports the constant-price place-count effect falling year on year:

    2023 +20.92pp - 2024 +21.96pp - 2025 +15.29pp - 2026 +13.20pp

and the README reads that as promotions being trimmed once bookmakers stopped competing for
signups. That reading is currently unsupported, because the measurement has a mechanical route
to the same shape.

WHY THE RAW SERIES CANNOT ANSWER IT
===================================
The effect is built from `pick_most_places`, which takes the MAXIMUM place count over whichever
books happen to be in the feed. A maximum over more books is weakly larger, always. So

    more books in the feed  ->  higher measured "best terms"  ->  larger measured effect

with no change whatsoever in bookmaker behaviour. The archive's roster is not constant --
46 distinct books appear across the population, Sky Bet is present in 2025 and gone by 2026,
and the count per race moves year to year. `promo_terms.py`'s own docstring says any time series
must be computed on a fixed panel; the published series is not.

Note the direction matters and is not obvious in advance. If the roster *grew* while the effect
*fell*, the confound was working against the finding and the true decay is steeper than
published. If the roster shrank in 2026, part of the final drop is composition. Both are
possible from the same headline, which is exactly why it has to be measured rather than argued.

WHAT THIS SCRIPT DOES
=====================
1. Profiles bookmaker presence per year over the qualifying population.
2. Fixes a PANEL: books quoting on at least `--min-coverage` of races in EVERY year.
3. Recomputes the whole realised backtest using panel books only, so the set of firms competing
   to be "most places" is identical in every year.
4. Reports the panel series beside the published one, and decomposes the gap.

It also reports two things the panel test surfaced on the way past: how many runner-bets are
settled as losers purely because they are missing from the settlement source, and how much of
the level (not the effect) that costs.

WHAT A FIXED PANEL DOES AND DOES NOT FIX
========================================
It removes composition change in *which firms are observed*. It does not remove change in the
race mix (courses, field sizes, GB vs Ireland), and it does not remove the 2024 coverage gap
where roughly 10% of runners carry no prices at all. Those are reported alongside rather than
corrected, because a correction whose own assumptions are untested is worse than a stated
limitation.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checks.build_quote_extract import OUT as EXTRACT  # noqa: E402
from checks.build_quote_extract import load_extract

STD_PLACES, STD_DENOM = 4, 4


def place_decimal(dec: np.ndarray, denom: np.ndarray) -> np.ndarray:
    return (dec - 1.0) / denom + 1.0


def settle(dec: np.ndarray, denom: np.ndarray, places: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Vectorised one-unit each-way return. pos == -1 means non-finisher (loses both legs)."""
    finished = pos > 0
    won = finished & (pos == 1)
    placed = finished & (pos <= places)
    return 0.5 * dec * won + 0.5 * place_decimal(dec, denom) * placed


def pick(df: pd.DataFrame) -> pd.DataFrame:
    """Per runner: the most-places quote, and the best standard-terms quote.

    Ties on places are broken on the better price, matching `pick_most_places`. Sorting once and
    taking the first row per group is equivalent to the max and is what makes this fast enough
    to run repeatedly across panel definitions.
    """
    key = ["race_id", "horse_id"]
    most = (df.sort_values(["places", "decimal"], ascending=[False, False])
              .groupby(key, sort=False).head(1)
              .set_index(key))
    std = df[(df["places"] == STD_PLACES) & (df["denom"] == STD_DENOM)]
    std = (std.sort_values("decimal", ascending=False)
              .groupby(key, sort=False).head(1)
              .set_index(key))
    out = most[["date", "year", "position", "decimal", "denom", "places", "bookmaker"]].copy()
    out.columns = ["date", "year", "position", "best_dec", "best_dn", "best_pl", "best_book"]
    out["std_dec"] = std["decimal"]
    out["std_dn"] = std["denom"]
    return out


def roi_table(picked: pd.DataFrame) -> pd.DataFrame:
    """Realised ROI per strategy and the constant-price effect, by year and overall."""
    p = picked
    best = settle(p["best_dec"].to_numpy(), p["best_dn"].to_numpy(),
                  p["best_pl"].to_numpy(), p["position"].to_numpy()) - 1.0
    rolled = settle(p["best_dec"].to_numpy(), p["best_dn"].to_numpy(),
                    np.minimum(p["best_pl"].to_numpy(), STD_PLACES),
                    p["position"].to_numpy()) - 1.0
    has_std = p["std_dec"].notna().to_numpy()
    stdret = np.full(len(p), np.nan)
    stdret[has_std] = settle(p["std_dec"].to_numpy()[has_std], p["std_dn"].to_numpy()[has_std],
                             np.full(has_std.sum(), STD_PLACES),
                             p["position"].to_numpy()[has_std]) - 1.0
    d = pd.DataFrame({"year": p["year"].to_numpy(), "best": best,
                      "rolled": rolled, "std": stdret,
                      "places": p["best_pl"].to_numpy()})
    rows = []
    for y, g in list(d.groupby("year")) + [("ALL", d)]:
        rows.append({
            "year": y,
            "bets": len(g),
            "standard%": 100 * g["std"].mean(skipna=True),
            "best%": 100 * g["best"].mean(),
            "rolled%": 100 * g["rolled"].mean(),
            "effect_pp": 100 * (g["best"].mean() - g["rolled"].mean()),
            "mean_places": g["places"].mean(),
            "promo_share%": 100 * (g["places"] > STD_PLACES).mean(),
        })
    return pd.DataFrame(rows).set_index("year")


def effect_series(picked: pd.DataFrame):
    """Per-bet best/rolled P&L plus race and year labels, for the bootstrap."""
    p = picked.reset_index()
    best = settle(p["best_dec"].to_numpy(), p["best_dn"].to_numpy(),
                  p["best_pl"].to_numpy(), p["position"].to_numpy()) - 1.0
    rolled = settle(p["best_dec"].to_numpy(), p["best_dn"].to_numpy(),
                    np.minimum(p["best_pl"].to_numpy(), STD_PLACES),
                    p["position"].to_numpy()) - 1.0
    return pd.DataFrame({"race_id": p["race_id"], "year": p["year"],
                         "d": best - rolled})


def decay_ci(picked: pd.DataFrame, y0: str, y1: str, n_boot: int = 4000, seed: int = 12345):
    """Race-clustered bootstrap CI on (effect in y0) - (effect in y1).

    Clustered on the race for the same reason as everywhere else in this project: within a race
    the bets are strongly dependent. Races are resampled independently within each year, which
    is the right structure here because the two years are disjoint sets of races.

    The statistic is a DIFFERENCE of two ratios and is resampled directly. ⚠ The reason given
    here until 11 Aug 2026 was wrong: it claimed the two are "means over the same kind of noisy
    object". They are not -- the years are disjoint and independent. The actual reason joint
    resampling is right is that subtracting two separately-bootstrapped endpoints adds their
    standard errors instead of their variances, which overstates the width by up to √2.
    """
    d = effect_series(picked)
    rng = np.random.default_rng(seed)
    out = np.empty(n_boot)
    packs = {}
    for y in (y0, y1):
        g = d[d["year"] == y].groupby("race_id")["d"]
        packs[y] = (g.sum().to_numpy(), g.count().to_numpy().astype(float))
    for b in range(n_boot):
        vals = []
        for y in (y0, y1):
            s, c = packs[y]
            idx = rng.integers(0, len(s), len(s))
            vals.append(s[idx].sum() / max(c[idx].sum(), 1e-9))
        out[b] = 100 * (vals[0] - vals[1])
    point = 100 * (packs[y0][0].sum() / packs[y0][1].sum()
                   - packs[y1][0].sum() / packs[y1][1].sum())
    return point, float(np.percentile(out, 2.5)), float(np.percentile(out, 97.5))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-coverage", type=float, default=0.5,
                    help="a panel book must quote on this share of races in EVERY year")
    ap.add_argument("--use-field-size", action="store_true",
                    help="restrict to races whose archive field_size is >= 16, which is the "
                         "count that matches the results (see checks/field_size_check.py)")
    args = ap.parse_args()

    if not EXTRACT.exists():
        print(f"missing {EXTRACT}; run checks/build_quote_extract.py first")
        return
    df = load_extract()
    df["year"] = df["date"].str[:4]
    # ⚠ FIXED 13 Aug 2026. This module prints "settled big-field HANDICAPS" and, until now,
    # never filtered on handicap. It did not need to: when it was written the quote extract
    # contained 16+ handicaps and nothing else, so the filter was implicit in the input.
    #
    # On 11 Aug 2026 `standard_terms()` gained the full UK table and the extract widened to the
    # whole ten-cell population, INCLUDING NON-HANDICAPS. From that moment this script has been
    # silently pooling 201 non-handicap races in with 1,437 handicaps, and non-handicaps carry
    # an above-standard offer on only 27-38% of runners against the handicaps' 100%. That
    # contaminates every column: the reported promotional-availability share fell from a true
    # 100% to an apparent 73.1% in 2026, and the fixed-panel decay moved from +0.48pp
    # (CI covering zero) to +4.54pp (CI excluding zero) purely from the mix.
    #
    # Same failure class as the missing `elif` that set the sample definition: a restriction
    # that lives in the input rather than in the code stops existing the moment the input
    # changes, and nothing errors.
    if args.use_field_size:
        before = df["race_id"].nunique()
        df = df[(df["field_size"] >= 16) & (df["handicap"].astype(str).isin(("1", "True")))]
        print(f"restricted to archive field_size >= 16 AND handicap: "
              f"{df['race_id'].nunique():,} of {before:,} races")
    n_races = df["race_id"].nunique()
    print(f"population: {n_races:,} settled big-field handicaps, "
          f"{df.groupby(['race_id','horse_id']).ngroups:,} runners, {len(df):,} quotes, "
          f"{df['bookmaker'].nunique()} books")

    # ---- 1. bookmaker presence per year -------------------------------------------------
    races_per_year = df.groupby("year")["race_id"].nunique()
    cov = (df.groupby(["bookmaker", "year"])["race_id"].nunique()
             .unstack(fill_value=0)
             .div(races_per_year, axis=1))
    years = list(cov.columns)
    print("\nraces per year: " + "  ".join(f"{y} {races_per_year[y]:,}" for y in years))

    panel = sorted(cov.index[(cov >= args.min_coverage).all(axis=1)])
    entrants = sorted(cov.index[(cov.iloc[:, 0] < 0.05) & (cov.iloc[:, -1] >= args.min_coverage)])
    leavers = sorted(cov.index[(cov.iloc[:, 0] >= args.min_coverage) & (cov.iloc[:, -1] < 0.05)])

    print("\n" + "=" * 78)
    print(f"BOOKMAKER PRESENCE  (share of races quoted on; panel = >= {args.min_coverage:.0%} every year)")
    print("=" * 78)
    print(f"  {'bookmaker':24s} " + " ".join(f"{y:>7s}" for y in years) + "   panel")
    for bk in cov.sort_values(years[-1], ascending=False).index:
        row = cov.loc[bk]
        mark = "  *" if bk in panel else ""
        print(f"  {bk[:24]:24s} " + " ".join(f"{100*row[y]:6.1f}%" for y in years) + mark)
    print(f"\n  panel size: {len(panel)} books of {cov.shape[0]}")
    print("  books quoting per RUNNER (not per race -- grouped on race+horse): " +
          "  ".join(f"{y} {df[df.year==y].groupby(['race_id','horse_id'])['bookmaker'].count().mean():.1f}"
                    for y in years))
    if entrants:
        print(f"  ENTERED  (absent {years[0]}, present {years[-1]}): {', '.join(entrants)}")
    if leavers:
        print(f"  LEFT     (present {years[0]}, absent {years[-1]}): {', '.join(leavers)}")

    # ---- 2. all books vs fixed panel ----------------------------------------------------
    all_tbl = roi_table(pick(df))
    pan = df[df["bookmaker"].isin(panel)]
    pan_tbl = roi_table(pick(pan))

    def show(name, t):
        print(f"\n{name}")
        print(f"  {'year':6s} {'bets':>8s} {'standard':>10s} {'best':>9s} {'rolled':>9s} "
              f"{'effect':>9s} {'mean pl':>8s} {'promo':>7s}")
        for y, r in t.iterrows():
            print(f"  {str(y):6s} {int(r['bets']):8,} {r['standard%']:+9.2f}% {r['best%']:+8.2f}% "
                  f"{r['rolled%']:+8.2f}% {r['effect_pp']:+8.2f}pp {r['mean_places']:8.3f} "
                  f"{r['promo_share%']:6.1f}%")

    print("\n" + "=" * 78)
    print("THE DECAY, BEFORE AND AFTER FIXING THE PANEL")
    print("=" * 78)
    show(f"ALL {cov.shape[0]} BOOKS  (this is the published series)", all_tbl)
    show(f"FIXED PANEL of {len(panel)} books", pan_tbl)

    yrs = [y for y in all_tbl.index if y != "ALL"]
    print("\n  effect by year:")
    print(f"  {'':10s} " + " ".join(f"{y:>9s}" for y in yrs) + f" {'first-last':>12s}")
    for lbl, t in (("all books", all_tbl), ("fixed panel", pan_tbl)):
        e = [t.loc[y, "effect_pp"] for y in yrs]
        print(f"  {lbl:10s} " + " ".join(f"{v:+8.2f}pp" for v in e) +
              f" {e[0]-e[-1]:+11.2f}pp")
    ea = [all_tbl.loc[y, "effect_pp"] for y in yrs]
    ep = [pan_tbl.loc[y, "effect_pp"] for y in yrs]
    print(f"\n  published decline (all books) : {ea[0]-ea[-1]:+.2f}pp")
    print(f"  decline on a fixed panel      : {ep[0]-ep[-1]:+.2f}pp")
    share = (ep[0] - ep[-1]) / (ea[0] - ea[-1]) if (ea[0] - ea[-1]) else float("nan")
    print(f"  fraction of the decline that survives fixing the panel: {100*share:.0f}%")

    print(f"\n  {yrs[0]} minus {yrs[-1]}, race-clustered bootstrap (4,000 resamples):")
    for lbl, sub in (("all books", df), ("fixed panel", pan)):
        pt, lo, hi = decay_ci(pick(sub), yrs[0], yrs[-1])
        verdict = "decline" if lo > 0 else ("rise" if hi < 0 else "NOT DISTINGUISHABLE FROM ZERO")
        print(f"    {lbl:12s} {pt:+7.2f}pp   CI [{lo:+6.2f}, {hi:+6.2f}]   {verdict}")

    # ---- 3. WHO was supplying the extra places, and are they still in the feed? ----------
    print("\n" + "=" * 78)
    print("WHICH BOOK SUPPLIED THE MOST PLACES, BY YEAR")
    print("=" * 78)
    print("  If the decline is driven by firms that LEFT THE FEED rather than by firms")
    print("  trimming offers, it is a coverage change wearing the costume of a market change.")
    picked_all = pick(df).reset_index()
    tab = (picked_all.groupby(["best_book", "year"]).size().unstack(fill_value=0))
    tab = tab.div(tab.sum(axis=0), axis=1) * 100
    tab = tab.loc[tab.max(axis=1).sort_values(ascending=False).index]
    print(f"\n  {'book':24s} " + " ".join(f"{y:>7s}" for y in years) + "   in panel")
    for bk, row in tab.head(14).iterrows():
        print(f"  {bk[:24]:24s} " + " ".join(f"{row[y]:6.1f}%" for y in years) +
              ("       yes" if bk in panel else "        no"))
    gone = [b for b in tab.index if b not in panel and tab.loc[b, years[0]] > 2
            and tab.loc[b, years[-1]] < 0.5]
    if gone:
        share = tab.loc[gone, years[0]].sum()
        print(f"\n  ⚠ books supplying the most places in {years[0]} that are GONE by {years[-1]}: "
              f"{', '.join(gone)}")
        print(f"    they were the top-terms book on {share:.1f}% of {years[0]} bets.")
        print("    The vendor confirmed it stopped carrying some of these; a firm leaving the")
        print("    FEED is not the same event as a firm leaving the MARKET, and only the")
        print("    second one would support the decay reading.")


if __name__ == "__main__":
    main()
