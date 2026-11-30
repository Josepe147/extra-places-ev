# What are promotional each-way extra places actually worth?

UK and Irish bookmakers advertise extra each-way places on big-field handicaps. Standard terms on
a 16+ runner handicap are **4 places at 1/4**; a book running a promotion might offer 5, 6 or 7.
This repository settles every such bet that was actually available, against real finishing
positions, and asks what the promotion returned.

**26,781 settled bets, 16+ runner handicaps, 2023-2026:**

| | realised ROI |
|---|---|
| best **standard-terms** offer available | **-15.73%** |
| **most places** available | **-5.43%** |
| **realisable value of extra places** | **+10.30pp** |

⚠ **Both sides lose money.** The result is a *difference*, and it is only meaningful stated
against the best standard terms that actually existed at the same moment. Nothing here is
modelled: real bookmaker prices, real terms, real finishing positions.

```bash
pip install -e .
python part1_extra_places/headline.py
```

## Layout

```
extra-places-ev/
│
├── part1_extra_places/          THE RESULT — finished
│   ├── headline.py                  the four ROI rows above, in one command
│   ├── promo_backtest.py            same settlement, broken down by year and place count
│   └── README.md                    why four rows and not two; what it does NOT show
│
├── eachway/               THE LIBRARY — all the real logic, unit tested
│   ├── promo_terms.py               what standard terms ARE, and how an each-way bet settles
│   ├── results_merge.py             one settlement source from two that disagree
│   ├── fair_price_v2.py             exchange consensus + overround guard      (part 2)
│   └── fair_value.py                per-runner EV of an offer vs fair value   (part 2)
│
├── checks/                      THE DEFENCE — each answers one attack on the result
│   ├── __init__.py
│   ├── field_size_check.py          is the "16+ runners" population really 16+ runners?
│   ├── unsettled_runners.py         how many bets lost only by being missing? (651 of 27,432)
│   ├── panel_audit.py               is the decay real, or the bookmaker roster changing?
│   ├── field_cells.py               every cell printed, including the unflattering ones
│   └── build_quote_extract.py       one expensive pass → the table the other four read
│
├── data_pull/                   GETTING THE DATA — no data is committed (licence)
│   ├── pull_racecards_pro.py        historical racecards + bookmaker odds, one file per date
│   ├── pull_results.py              settled finishing positions and industry SP
│   ├── record_odds.py               the live recorder, polls every 3 min near off-time
│   ├── verify_pull.py               audits the archive BEFORE the subscription lapses
│   └── _ratelimit.py                deliberately slower than the documented ceiling
│
├── part2_live_prices/           WORK IN PROGRESS — does the edge survive moving prices?
│   ├── backtest.py                  the strategy on recorded price paths
│   ├── live_value.py                live alerting on qualifying races
│   ├── score_fair_sources.py        regenerates the log-loss table and overround bands
│   └── README.md                    what is and is not established
│
├── tests/                       43 tests: settlement logic, panel audit and alerter
│   ├── test_promo_terms.py          34
│   ├── test_panel_audit.py           7
│   └── test_alerter.py               2
│
├── docs/                        THE EVIDENCE CHAIN
│   ├── PRE_REGISTRATION_2026-08-11.md    plan and three predictions for a later data extension
│   ├── PRE_REGISTRATION_NOTES.md         what it covers, its timing evidence and old file names
│   └── PRESCRAPE_MANIFEST_2026-08-12.txt SHA-256 of the inputs, recorded before the rebuild
│
├── .github/workflows/ci.yml     ruff + pytest on every push
├── README.md
├── pyproject.toml
├── .gitignore
└── .env.example
```

**Two files produce numbers**: `part1_extra_places/headline.py` and
`part2_live_prices/backtest.py`. Everything else feeds them, is the library they call, or defends
a decision they made.

### `part1_extra_places/` — the finished result

| | |
|---|---|
| [`headline.py`](part1_extra_places/headline.py) | the four rows above, in one command |
| [`promo_backtest.py`](part1_extra_places/promo_backtest.py) | the same settlement with the full breakdown by year and by place count |
| [`README.md`](part1_extra_places/README.md) | why it is four rows and not two, and what the result does **not** show |

### `eachway/` — the library

| | |
|---|---|
| [`promo_terms.py`](eachway/promo_terms.py) | what standard terms *are* (field size and handicap status decide it), how an each-way bet settles, and every edge case. The substance lives here |
| [`results_merge.py`](eachway/results_merge.py) | one settlement source from two that do not overlap and disagree on horse identity |
| [`fair_price_v2.py`](eachway/fair_price_v2.py) | all-source exchange consensus with the overround guard *(part 2)* |
| [`fair_value.py`](eachway/fair_value.py) | per-runner EV of an offer against fair value *(part 2)* |

The entry points are deliberately thin — they select, loop and total. A rewritten "concise"
analysis would duplicate this logic and drift from the tested code.

### `checks/` — what makes the numbers defensible

Each answers one specific attack on the result.

| | |
|---|---|
| [`field_size_check.py`](checks/field_size_check.py) | is the "16+ runners" population actually 16+ runners? The count came from an archive field nobody had verified |
| [`unsettled_runners.py`](checks/unsettled_runners.py) | how many bets were booked as losers only because the horse was missing from settlement? (651 of 27,432) |
| [`panel_audit.py`](checks/panel_audit.py) | is the year-on-year decay real, or just the bookmaker roster changing? |
| [`field_cells.py`](checks/field_cells.py) | every cell printed, including the bad ones — the 16+ restriction began as a missing branch, not a measured choice |
| [`build_quote_extract.py`](checks/build_quote_extract.py) | one expensive pass over the archive into the compact table the other four read |

### `data_pull/` — getting the data

Raw market data is **not** committed. Redistributing The Racing API's archive is prohibited by
licence; findings belong here, the archive does not.

| | |
|---|---|
| [`pull_racecards_pro.py`](data_pull/pull_racecards_pro.py) | historical racecards plus bookmaker odds, one file per date |
| [`pull_results.py`](data_pull/pull_results.py) | settled finishing positions and industry SP |
| [`record_odds.py`](data_pull/record_odds.py) | the live recorder: polls every 3 min inside 90 min of a race |
| [`verify_pull.py`](data_pull/verify_pull.py) | audits the archive *before* the subscription lapses, while a gap can still be filled |
| [`_ratelimit.py`](data_pull/_ratelimit.py) | deliberately slower than the documented ceiling |

### `part2_live_prices/` — the live work, **in progress**

Whether the edge survives contact with prices that move. See its
[README](part2_live_prices/README.md) for what is and is not established.

### `docs/` — the evidence chain

[`PRE_REGISTRATION_2026-08-11.md`](docs/PRE_REGISTRATION_2026-08-11.md) was written for a later
extension of the sample, and sets out that analysis and three predictions. **It does not cover
the result above, the +10.30pp gain against the best standard terms actually available, where
both sides still lost money. That result is not pre-registered and not out of sample.**
[`PRE_REGISTRATION_NOTES.md`](docs/PRE_REGISTRATION_NOTES.md) explains the old file names and the
limits of the timing evidence.
[`PRESCRAPE_MANIFEST_2026-08-12.txt`](docs/PRESCRAPE_MANIFEST_2026-08-12.txt) is the SHA-256
manifest recorded after the scrape and before the results were rebuilt. The manifest lists the library
under its former directory name and is left exactly as it was recorded — editing it would defeat
its purpose. The pre-registration was written
2026-08-11 18:28 and the results file 2026-08-12 01:08, six hours and forty minutes later.
**That ordering rests on filesystem timestamps and hashes, not commit history, and is weaker than
a commit hash. It is described that way on purpose.**

## Tests

```bash
pip install -e ".[dev]"
pytest -q
```

43 tests over the settlement logic, the panel audit and the alerter. `ruff check .` is clean; the rule set is
pinned in `pyproject.toml` so CI and a local run give the same answer.

## Credentials

`data_pull/` needs a Racing API account. Copy `.env.example` to `.env` and fill it in; `.env` is
gitignored.
