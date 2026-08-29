# Part 2 — live prices, and what a fair price should be made of

**Work in progress.** Part 1 measured a *difference*: extra places are worth about ten points
more than standard terms, and both sides still lose. Turning that into a profit needs a
**selection layer** — deciding which runners to back — and that needs something Part 1 never
had: a **price path**. The archive has one price per runner per race. This part records prices
every three minutes and asks what can be done with them.

Recording began 17 August 2026. Everything below rests on four days.

---

## The finding so far: the fair price was single-sourced, and it broke

`eachway/fair_value.py` declares `EXCHANGES = ("Betfair Exchange",)`. Smarkets and
Matchbook are recorded at every poll and were never read. Backtesting the strategy exposed what
that costs: **half the qualifying offers existed only because Betfair disagreed with both
peers**, on illiquid longshots where the last traded price is one small bet at a silly number.

One runner, one hour, four feeds:

```
T-min   Bet365   Betfair   Smarkets   Matchbook
   49     101       38        200        140
   31     101       38        200        150
   28     126       38        180        110
```

Betfair is the outlier. Pricing the book off it alone makes Bet365's 101 look like enormous
value. It is not.

## The rule that came out of it

Every source was scored on **log loss against 107 settled races** at five points before the off —
a test on outcomes, independent of strategy profit, so it cannot have been fitted to it.

| step | rule | evidence |
|---|---|---|
| **1. Gate** | complete book from **≥ 2 of the 3 exchanges**, else skip the race | 12 of 12 Betfair-only races were also overround-bloated. Costs 12% of races |
| **2. Price** | **median** of the available exchange prices | robustness, not accuracy — see below |
| **3. De-overround** | **power**, not proportional | won at every window for every source, 40 of 40 comparisons |
| **4. Guard** | skip the snapshot if the book sums above **1.10** | the detector below |
| **5. Cap** | ignore apparent EV above **+20%** | redundant once 1–4 are in place, but free |

⚠ **The case for the median is robustness, not accuracy.** On average Betfair alone is *better*
than the median (log loss 1.8881 vs 1.8926 at T−15). A corrupted price on a 100/1 shot barely
moves the winner's probability, so an accuracy test never sees it — but it destroys the EV on
that runner, which is the only number the strategy acts on. Do not defend the median by claiming
it predicts better.

**The overround is a corruption detector, and it needs no second exchange.** A Betfair back book
should sum to about 1.03:

| Betfair overround | snapshots | median worst runner (peer ÷ Betfair) | some runner > 2× off |
|---|---|---|---|
| ≤ 1.05 | 197 | 1.10× | **6%** |
| 1.05 – 1.15 | 64 | 1.70× | 34% |
| 1.15 – 1.40 | 6 | 5.32× | **100%** |
| > 1.40 | 3 | 16.45× | **100%** |

⚠ It is **blunt against single-runner corruption**: one runner priced at 38 instead of 200 adds
only about 0.02 to the total, which in a big field stays under the guard. That is why the peer
comparison in step 2 is still needed.

## What it does to the strategy

| | Betfair alone, proportional | the rule above |
|---|---|---|
| settled bets | 54 | 20 |
| **median price backed** | **81.0** | **5.2** |
| promotional offers | 7 | 9 |
| runners placed | 10 | 12 |
| cash-outs fired | 28 | **0** |

It stops hunting 100/1 shots on standard terms and starts backing ordinary horses with genuine
extra places — which is what it was designed to do.

## 🔴 What is NOT established

**No profit figure here is significant.** Clustered by race, every entry threshold's confidence
interval includes zero:

| entry EV | bets | races | ROI | 95% CI (clustered by race) |
|---|---|---|---|---|
| ≥ 2% | 136 | 15 | +20.8% | −21% to +62% |
| ≥ 5% | 74 | 12 | +48.2% | −33% to +126% |
| ≥ 10% | 20 | 6 | +110.5% | −44% to +360% |
| ≥ 15% | 6 | 4 | +309.1% | −55% to +607% |

ROI rises with the threshold and so does the noise. **Choosing 15% because it backtests best
would be fitting to six bets.** The threshold is instead set by a measurement: the same offer's
EV moves by a **median of 3.2 points** depending on which exchange prices it (75th percentile
6.3pp, 90th 13.3pp). A threshold below that is betting on which exchange you happened to read.

## Files

| file | what it does |
|---|---|
| [`backtest.py`](backtest.py) | the strategy, end to end, on the recorded paths |
| [`../eachway/fair_price_v2.py`](../eachway/fair_price_v2.py) | the rule above, as a module. Raises rather than returns `None`, so a caller cannot silently price a corrupted book |
| [`score_fair_sources.py`](score_fair_sources.py) | regenerates the log-loss table and the overround bands |
| [`../data_pull/record_odds.py`](../data_pull/record_odds.py) | the recorder. Polls every 3 min inside 90 min of a race, 15 min otherwise |
| [`live_value.py`](live_value.py) | live alerting on qualifying races |

```bash
python part2_live_prices/backtest.py                  # the recommended method
python part2_live_prices/backtest.py --fair betfair   # the old single-source method
python part2_live_prices/score_fair_sources.py --rebuild        # re-derive the evidence
```

⚠ **Recorder coverage is the binding constraint.** Of 134 races captured, only 47 have data
through the last 30 minutes — the window the strategy uses. The recorder cannot keep a laptop
awake through a closed lid, and one afternoon was lost that way. On a race day the lid stays open.
