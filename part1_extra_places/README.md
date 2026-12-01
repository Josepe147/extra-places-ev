# Part 1: what promotional extra places are worth

Some UK and Irish bookmakers pay extra each-way places on big-field handicaps. On a handicap with 16 or more runners, standard terms are four places at a quarter of the odds. This part asks what taking the most places returned, compared with the best standard terms actually available on the same runner. It covers April 2023 to August 2026.

```bash
python part1_extra_places/headline.py
```

The command needs data that is not in this repository. See [Data and reproduction](../README.md#data-and-reproduction).

## The result

```
1,437 races, 26,781 settled runners, 651 dropped as unsettled
population: handicaps with 16+ runners

  #  strategy                                        ROI                95% CI
  1  best STANDARD-TERMS offer available         -15.73%   [ -17.62,  -13.86]
  2  MOST PLACES available                        -5.43%   [  -7.28,   -3.36]
  3  same book, price AND fraction, 4 places     -25.52%   [ -27.35,  -23.54]
  4  same book & price, real 4 places @ 1/4      -18.03%   [ -19.97,  -15.94]

  A. REALISABLE     2 - 1   vs the best standard offer that existed       +10.30pp   <-- main result
     95% CI on gain A, races resampled together: [+9.38, +11.28]pp
  B. SAME PRICE     2 - 4   vs the same book at real standard terms      +12.60pp
  C. DECOMPOSITION  2 - 3   vs the same book at 4 places / its own 1/5  +20.09pp   <-- not a placeable bet
```

Run on 1 December 2026, using finishing positions saved on 21 August 2026.

## How to read it

- **A is the main result.** It is the gain against the best standard terms actually available. Rows 1 and 2 both lost money.
- **The offers in rows 1 and 2 are recorded in the archive.** That does not show that they could still be taken, or how much could be staked.
- **B is a calculated comparison.** It keeps the bookmaker and price from row 2 and settles them at four places at a quarter.
- **C isolates the number of places.** It cuts row 2 to four places but keeps its fraction. Where that fraction is a fifth, the result is worse than standard terms, so C is not what the promotion was worth. It is about ten points larger than A, so the two should not be mixed up.

Whole races are resampled for the intervals, because runners in one race share a result. Files are read in a fixed order and the random seed is fixed.

## A wider sample

[`checks/field_cells.py`](../checks/field_cells.py) repeats the comparison across ten groups, split by field size and by handicap or non-handicap. For 2023 to 2025, the gain against the best standard offer for each group's terms was 7.39 points, and both sides lost (-8.15% against -15.80%). It is a different sample from the 10.30 figure, so the two should not be compared directly. It was rerun on 1 December 2026 and needs [`checks/build_quote_extract.py`](../checks/build_quote_extract.py) to be run first.

## Choices that affect the result

- **A runner with no recorded result is left out, not counted as a loser.** This removed 651 of 27,432 runners, 586 of them from 2023.
- **Standard terms depend on field size and on whether the race is a handicap.** A 20-runner race that is not a handicap pays three places at a fifth, so four places there is an extra place.

## Where the code is

`headline.py` selects the races, loops over them and adds up the returns. The each-way settlement and the terms table are in [`eachway/promo_terms.py`](../eachway/promo_terms.py), which has unit tests.
