# What are promotional each-way extra places actually worth?

Each-way terms, bookmaker promotions and what the bets returned.

This project asks what promotional extra places returned on big-field handicaps in UK and Irish horse racing. It settles each-way bets at each bookmaker's recorded price and terms against recorded finishing positions. It also includes tools that record how prices and terms change, and flag offers before a race.

## The question

An each-way bet is two equal bets, one on the horse to win and one on it to place. The place part pays a fraction of the win odds. On handicaps with 16 or more runners, standard terms are four places at a quarter of the odds. Some bookmakers pay extra places, often at a smaller fraction, and at their own price. Does taking the most places return more than the best standard terms actually available on the same runner?

## Two findings

**1. Extra places lost less than standard terms, but both lost.** Across 1,437 races and 26,781 settled runners, from April 2023 to August 2026:

| Offer taken on each runner | Return per bet | 95% interval |
|---|---|---|
| Best standard terms actually available | -15.73% | -17.62% to -13.86% |
| Most places available | -5.43% | -7.28% to -3.36% |

The gain was 10.30 percentage points (95% interval 9.38 to 11.28) against the best standard terms actually available, and both sides still lost money. Split by year, the gain over the same baseline was 10.84 points (9.74 to 12.03) for 2023 to 2025 and 8.14 points (6.46 to 9.85) for 2026, with both sides losing in each period. The split was made after the results had been seen.

**2. No profitable way of choosing runners has been shown.** A second test estimated what each offer was worth and backed a runner only when its best-valued offer was above zero.

| Period | Selected bets | Return (95% interval) | Backing every runner |
|---|---|---|---|
| 2023 to 2025, treated as in sample | 3,639 | +12.74% (3.19% to 24.66%) | -3.50% on 16,516 bets |
| 2026 | 409 | -8.71% (-19.62% to 2.98%) | -9.12% on 1,889 bets |

The gain seen in the earlier years did not appear in 2026. The 2026 sample is only 104 races, its interval includes both profit and loss, and those races had already been examined with an earlier pricing method. It does not show that the rule works, or prove that no rule could. This test covers 1,118 races that could be priced by two methods, so its returns for every runner differ from finding 1. Its script is not in this repository. The figures come from a run saved on 23 August 2026 and were reproduced on 30 November 2026.

![Return by offer taken, for the whole sample, 2023 to 2025 and 2026](results/fig_headline.png)

*Return per bet when taking the best standard terms actually available (blue) or the most places (orange), on handicaps with 16 or more runners. Both lost in every period shown. The bars are 95% intervals for each return, not for the gain between them. The 2026 results had been seen before this split, so it is not a clean out-of-sample test.*

## Method in brief

- **Races.** Handicaps with at least 16 runners, using the runner count in the racecard archive.
- **The two offers.** For each runner, the standard offer is the best price among bookmakers paying exactly four places at a quarter. The other is the offer with the most places, using the better price to break a tie. It does not look for the best fraction. Exchanges are left out of both.
- **Settlement.** Each bet is one unit, split equally between win and place, and settled at that offer's own price, places and fraction. Nothing in finding 1 is estimated by a pricing model.
- **Uncertainty.** Whole races are resampled 2,000 times, because runners in one race share a result. For the gain, both offers are resampled together.
- **Choosing runners (finding 2).** Each runner's win chance comes from the median price across all sources, including the bookmaker being backed, with the margin removed. Place chances are then simulated.
- **Live tools.** [`record_odds.py`](data_pull/record_odds.py) records price and each-way terms changes. [`live_value.py`](part2_live_prices/live_value.py) flags runners above set expected-value thresholds on major races with a complete book of prices. The alerts have not been shown to make money.

## Data and reproduction

Racecards, bookmaker odds and results from August 2025 come from The Racing API, which needs a paid account. Results from April 2023 to early August 2025 come from a scraped file, and its scraper is not included. **A subscription alone will therefore not reproduce finding 1.** None of The Racing API archive is in this repository, because the licence does not allow the archive to be redistributed.

The tests run without any data:

```bash
pip install -e ".[dev]"
ruff check .
pytest -q
```

With the data arranged under `data/`, these print the figures for finding 1 and draw the chart:

```bash
pip install -e ".[chart]"
python part1_extra_places/headline.py
python part1_extra_places/headline_chart.py
```

The figures for finding 1 and the chart were recalculated on 30 November and 1 December 2026, using finishing positions saved on 21 August 2026. Those positions were not rebuilt from the raw results.

The collection scripts in `data_pull/` need Racing API login details. Copy `.env.example` to `.env` and fill it in. Git ignores `.env`.

## Limitations

- **A gain is not a profit.** Taking the most places still lost money on average.
- **Not tested in advance.** The result in finding 1 was not pre-registered and is not out of sample.
- **Prices.** The archive gives one price for each bookmaker on each runner. It does not show whether that price could still be taken, or how much could be staked. The terms are a record from near the off, not an official settlement figure.
- **Settlement shortcuts.** Dead heats are not reduced, which slightly overstates some win returns. Deductions for late non-runners are not applied.
- **Bookmaker coverage.** The bookmakers in the archive change over time, so periods are not like for like.
- **Missing results.** 651 runners with no recorded result were left out, not counted as losers.
- **Earlier results.** In the scraped results, finishing order is inferred from the order of runners on the page. That order also gives a number to horses that did not finish. A check of saved result pages on 1 December 2026 found three of them counted as placed in finding 1. Correcting them moves the gain against the best standard terms actually available from 10.30 to 10.28 points, with both sides still losing money. This check is not in this repository.
- **Different coverage.** 116 runners had no standard-terms offer. Using only runners with both offers changed the gain by less than 0.1 points in a separate check that is not in this repository.
- **Past data.** These results describe April 2023 to August 2026. They say nothing certain about current prices or terms.

## Further reading

- [part1_extra_places/README.md](part1_extra_places/README.md): the comparisons behind finding 1
- [part2_live_prices/README.md](part2_live_prices/README.md): the live price work
- [docs/PRE_REGISTRATION_2026-08-11.md](docs/PRE_REGISTRATION_2026-08-11.md): the plan for a later extension to other field sizes, kept as written. It does not cover the findings above
- [docs/PRE_REGISTRATION_NOTES.md](docs/PRE_REGISTRATION_NOTES.md): what had already been seen, the limits of its timing evidence and old file names
- [docs/PRESCRAPE_MANIFEST_2026-08-12.txt](docs/PRESCRAPE_MANIFEST_2026-08-12.txt): file hashes recorded before the results were rebuilt. File times are weaker evidence than Git history

## Licence

Code is MIT licensed (see [LICENSE](LICENSE)). The licence covers this repository's code only. It does not grant any rights in data from The Racing API or any other source.
