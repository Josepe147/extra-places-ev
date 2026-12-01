# Part 2: live prices

**Work in progress. Nothing here has been shown to make money.**

Part 1 compares two kinds of offer, and both lost. Making money would need a way to choose which runners to back. This part records how prices and each-way terms change before a race, and applies a rule that flags offers.

## What the code does

**Recording.** [`record_odds.py`](../data_pull/record_odds.py) saves changes in prices and terms. By default it checks every 3 minutes within 90 minutes of a race, and every 15 minutes otherwise.

**Estimating a fair price.** For each runner, the backtest takes the median price across all other sources, leaving out the bookmaker being backed. It needs at least eight sources. The bookmaker margin is removed using the power method, and place chances are simulated. Each each-way offer is then valued against these estimates.

**Data checks.** A snapshot is skipped if any runner lacks a fair price, or if the implied probabilities add up to more than 1.45. An expected value above 50% is ignored as a likely data error.

**Alerts.** [`live_value.py`](live_value.py) checks major races in the last 30 minutes: Class 1 or 2, pattern races, or a prize of at least £20,000. By default it sends an alert when two or more runners are above 10% expected value, or one is at least 20%.

The alerter and the backtest do not estimate the price in quite the same way. The alerter includes the bookmaker being backed in the median. The backtest leaves it out.

## Why the fair price changed

An earlier version used Betfair Exchange alone. On thinly traded long shots, its price could differ sharply from the other exchanges and make an offer look much better than it was. The current code draws on many sources. The older functions remain in [`eachway/fair_value.py`](../eachway/fair_value.py), and some are still used.

## What is not established

- **Profit.** The recorded price paths cover a short period and too few bets to judge a return.
- **Choosing runners.** No profitable way of doing this has been shown. See [finding 2](../README.md#two-findings).
- **Alerts.** They have not been shown to make money. An alert shows what the rule would pick. It is not a reason to stake.
- **Cash-out.** The backtest assumes a bookmaker takes 10% off fair value. That figure has not been measured.
- **Coverage.** Recording stops when the computer sleeps, so there are gaps.

The recorded price data is not in this repository.

## Files

| File | What it does |
|---|---|
| [`backtest.py`](backtest.py) | Runs the rule on the recorded price paths |
| [`live_value.py`](live_value.py) | Flags offers in races about to start |
| [`score_fair_sources.py`](score_fair_sources.py) | Scores price sources against race winners and checks whether exchange books add up |
| [`../eachway/fair_price_v2.py`](../eachway/fair_price_v2.py) | Fair price estimates and data checks |
| [`../data_pull/record_odds.py`](../data_pull/record_odds.py) | The recorder |

With recorded data and results under `data/`:

```bash
python part2_live_prices/backtest.py                    # all sources except the bookmaker being backed
python part2_live_prices/backtest.py --fair betfair     # the older Betfair-only method
python part2_live_prices/score_fair_sources.py --rebuild
```
