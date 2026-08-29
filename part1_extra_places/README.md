# Part 1 — what promotional extra places are worth

**One question, one command, one number.**

UK and Irish bookmakers advertise extra each-way places on big-field handicaps. Standard terms
on a 16+ runner handicap are 4 places at 1/4; a book running a promotion might offer 5, 6 or 7.
This asks what taking the promotion actually returned, against taking the best standard offer
instead, across every such race in the data.

```bash
python part1_extra_places/headline.py
```

## The result

```
1,437 races, 26,781 settled runners, 651 dropped as unsettled
population: handicaps with 16+ runners

  #  strategy                                        ROI                95% CI
  1  best STANDARD-TERMS offer available         -15.73%   [ -17.62,  -13.86]
  2  MOST PLACES available                        -5.43%   [  -7.28,   -3.36]
  3  same book, price AND fraction, 4 places     -25.52%   [ -27.35,  -23.54]
  4  same book & price, real 4 places @ 1/4      -18.03%   [ -19.97,  -15.94]

  A. REALISABLE     2 - 1   vs the best standard offer that existed   +10.30pp
  B. SAME PRICE     2 - 4   vs the same book at real standard terms   +12.60pp
  C. DECOMPOSITION  2 - 3   vs the same book at 4 places / its own 1/5 +20.09pp
```

*Verified output, 21 August 2026. The four ROIs match the originally published figures to the
digit. Interval endpoints move by about 0.1pp between runs because the race-clustered bootstrap
resamples in whatever order the racecards are globbed — the point estimates do not move.*

**A is the number.** Both sides are bets that existed and could have been placed, so it is what
a punter captures by shopping for the promotion instead of taking standard terms.

Confidence intervals are race-clustered — runners in the same race share a result, so treating
bets as independent would understate them.

## What this does not show

⚠ **Row 1 and row 2 are both losing bets.** The finding is a *difference*: extra places are worth
about ten points more than standard terms. It is not that backing every promotional runner makes
money — it loses 5.43%.

Turning a difference into a profit needs a **selection layer**: deciding which runners to back.
That is a separate and much weaker claim, measured on a small fraction of the data, and it is
where [Part 2](../part2_live_prices/) now lives.

⚠ **Row C is the trap.** Rolling the place count back while keeping the promotion's own 1/5
fraction produces "4 places at 1/5" — a product nobody sells, and worse than standard terms. It
is a clean decomposition and a bad answer to "what was the promotion worth", because the
comparison bet could not have been placed. Quoting C instead of A inflates the effect by ten
points, and it survives right up until someone asks which bookmaker was offering it.

⚠ **The +10.30pp figure is the 16+ runner population.** A wider ten-cell population gives
+7.39pp (−15.80% → −8.15%). They are different samples and are easy to confuse.

## Where the work is

`headline.py` is deliberately thin — it selects the population, loops, and totals. The each-way
identity, the terms table, and the edge-case decisions live in
[`eachway/promo_terms.py`](../eachway/promo_terms.py), which is unit tested.

Two decisions in that module are worth reading before quoting anything:

- **A horse missing from the settlement source is dropped, not booked as a loser.** It was 651 of
  27,432 bets and concentrated in the window settled by a name-matched scrape, so the bias
  tracked the *data source* rather than the sport.
- **Standard terms depend on field size and on whether the race is a handicap.** A 20-runner
  maiden is still 3 places at 1/5, so an offer of 4 places there *is* promotional.

Full derivation, audits, pre-registration and the reproduction report:
[`docs/`](../docs/).
