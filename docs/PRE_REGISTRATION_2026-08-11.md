# Pre-registration — the small-field settlement extension

**Written 11 August 2026, while the scrape is roughly one quarter through and none of the data
it will produce has been seen by anyone.** That is the entire point of the document. It is
timestamped in git before the CSV it describes exists.

---

## Why this exists

The sample is about to grow in a way that is easy to abuse. Until today Part 2 ran on 16+ runner
handicaps because `standard_terms()` had one branch written; with the full UK table the
population went to 13,163 settled races. But the pre-August-2025 window has settlement **only
for 16+ handicaps**, because the original scrape only ever fetched those. So the current cell
table is confounded by construction:

```
cell          where its races come from
05-07 hcap    almost entirely Aug 2025 onward   (API)
08-11 hcap    almost entirely Aug 2025 onward   (API)
12-15 hcap    almost entirely Aug 2025 onward   (API)
16-19 hcap    the full four years               (scrape + API)
20+   hcap    the full four years               (scrape + API)
```

The running scrape fills that in. When it lands, **every number in the cell table moves at once,
and the sample grows by roughly 60%.** A result chosen after seeing that is worthless. So the
decisions get made now.

The project's own record is the reason to bother. The banned +26% figure was a slice picked
after the fact; the retired decay series was a maximum over a changing panel; the staleness
hypothesis looked right at n=16 races and reversed at n=1,425. Three times, the failure was not
arithmetic — it was a choice made after seeing the numbers.

---

## 1. What is being added, exactly

`run_scrape.bat` with `MIN_FIELD=8`, window 2023-04-07 → 2025-08-05, handicaps only.
14,790 qualifying races, of which ~2,500 were already cached. Output replaces
`data/processed/scraped_results.csv` in full.

**Expected additions, stated in advance so a large miss is visible as a miss.** From the
1-in-6-day survey of the archive, scaled to the 28-month scrape window:

| cell | races expected to gain |
|---|---|
| 08-11 handicap | ~8,800 |
| 12-15 handicap | ~4,100 |
| 16+ handicap | ~0 (already scraped) |

⚠ **If the realised additions are wildly below these, something failed silently** — which is
exactly how the 12-hour-clock URL bug destroyed 96% of the first scrape while reporting success.
The check is on **parsed races**, never on pages cached.

---

## 2. The primary analysis, fixed now

Unchanged from `checks/field_cells.py` as it stands today:

- **Population**: handicaps and non-handicaps with an each-way market, `field_size >= 5`, with
  settlement. Runners absent from settlement are **dropped**, not booked as losers.
- **Cells**: `promo_terms.field_bucket` — 05-07, 08-11, 12-15, 16-19, 20+ — crossed with
  handicap / non-handicap. **Ten cells, fixed. No cell may be split, merged or added after the
  data lands.**
- **Primary statistic**: REALISABLE value — most places available, minus the best
  standard-terms offer that existed at the same moment. Not the +20pp decomposition.
- **Intervals**: race-clustered bootstrap, 2,000 resamples, seed 12345.
- **Hold-out**: 2026 reported separately and never used to choose anything.
- **Reporting rule**: every cell is printed, including the losing ones, in every table.

---

## 3. The three predictions

Written blind. Each is falsifiable and each will be reported as hit or missed.

**P1 — the promotion's value survives the sample growing.**
Pooled REALISABLE stays positive with a CI excluding zero, in sample and in the 2026 hold-out.
Currently +6.50pp and +4.89pp.
*Falsified if*: either interval crosses zero.

**P2 — the value continues to track availability, not field size directly.**
Rank-correlate the ten cells' REALISABLE value against their promotional-availability rate.
Currently the three ~100%-availability cells are the three most valuable.
*Falsified if*: Spearman rho across the ten cells is below +0.5, or if a low-availability cell
lands in the top three.

**P3 — the 08-11 and 12-15 cells MOVE, and probably downward.**
Those cells are currently almost pure 2025-26. Adding 2023-25 pulls in the years when the raw
place-count effect looked largest, so the naive expectation is that they rise — but the same
years are where the bookmaker roster was thinnest, and a thinner panel means a lower maximum
over books, which pushes measured value *down*. Net: **I expect 12-15 handicap to fall from
+9.99pp to somewhere in +6 to +10pp**, and I am explicitly recording that I am unsure of the
sign.
*Falsified if*: it lands outside +4 to +12pp.

---

## 4. The confound the new data creates, and how it will be handled

Filling in the early years does not remove the source-window problem, it **changes** it. After
the scrape, every cell spans both sources — but the *mix* still differs by cell, and the two
sources fail differently (the scrape joins on horse name and drops what it cannot match; the API
keys on its own id). The 2023 missing-runner rate was 8.6% against 0.2–0.4% later.

**Committed in advance:**

1. `field_cells.py` gains a `source` column — scrape or API — and every cell reports its mix.
2. The primary table is recomputed **within each source separately**. If the two disagree by
   more than the intervals allow, the pooled number is not quoted without that stated.
3. **No cell is dropped for having an awkward mix.** It is reported with the mix shown.

---

## 5. What will NOT be done

- **No new cell definitions.** Not by going, not by course, not by class, not by month.
- **No threshold tuning.** The EV threshold in the opportunity scan (superseded by `part2_live_prices/backtest.py`) stays where it is.
- **No dropping of the losing cells** from any table, ever.
- **No re-running with a different `MIN_FIELD` and quoting whichever looks better.**
- **No quoting of the pooled ALL row without the per-cell table beside it.**

If any of these turns out to be genuinely necessary, it gets done as a **new, labelled,
post-hoc analysis** with that word attached — not folded into the primary result.

---

## 6. Known limits that the scrape does NOT fix

- **The validation window still only covers 16+.** `compare_results_sources.py` validated the
  scrape's inferred finishing order on 150 races, all 16+ handicaps, Aug–Dec 2025. The running
  scrape stops at 2025-08-05, so **small-field order inference remains unvalidated.** Fix by
  re-running the validation scrape with `--min-field 8 --start 2025-08-06 --end 2025-12-31
  --out data/processed/validation_scrape.csv` **after** the main scrape finishes, so the two do
  not compete for the site.
- **The 26pp modelled-vs-realised gap stays unexplained.** Staleness was refuted on 11 Aug. The
  surviving candidate is the winner's curse — EV selects on a high bookmaker price against a
  *noisy* exchange price, and errors-in-variables plus selection overstates EV with no lag at
  all. **Pre-registered test, to be run after the scrape:** perturb the exchange price with
  noise of the magnitude implied by Part 1's calibration bands, re-run the selection rule, and
  measure how much apparent EV that manufactures on its own. If it reproduces something close
  to 26pp, the gap is explained and the selection layer is largely an artefact.
- **Betfair coverage is three Marches.** Cheltenham-heavy, so the deepest markets in the year.
- **Promotional availability measured from this archive is a lower bound**, because Sky Bet and
  Paddy Power are not carried throughout.

---

## 7. How to check this was honoured

`git log` this file, then `git log` the results. If this file is not older than the CSV and the
updated tables, the pre-registration is worthless and should be described as such.
