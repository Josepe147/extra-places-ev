# Notes on the pre-registration

[`PRE_REGISTRATION_2026-08-11.md`](PRE_REGISTRATION_2026-08-11.md) is the original file, unchanged.
It is 7,736 bytes, and its SHA-256 matches its line in
[`PRESCRAPE_MANIFEST_2026-08-12.txt`](PRESCRAPE_MANIFEST_2026-08-12.txt):

```
f827b0bea4a3873da84c11fbad027b13b7bbbb5422766da2d6bd619ea6d74869
```

An earlier version of this repository changed two lines of it to use newer names. The original
has been restored, and the old names are explained below instead.

## What it covers

It was written for a later extension of the sample: adding finishing positions for smaller
fields before August 2025. It sets out that analysis and three predictions. The outcomes of those
predictions are not yet written up in this repository.

Some results were already known when it was written. It says the sample had reached 13,163
settled races, quotes results from it, and shows that the 16+ runner groups already had results
for the full period.

**It does not pre-register the +10.30pp result on the front page.** That result, on 16+ runner
handicaps, is not pre-registered and is not out of sample. It is the gain from extra places
against the best standard terms actually available, and both sides of that comparison lost money.

## Timing evidence

The file says it is timestamped in Git, and its section 7 asks the reader to check `git log`.
That check cannot be run, because the project was not under version control at the time. The
manifest says so at the top.

What supports the order is weaker: file modification times and hashes. They put the
pre-registration at 18:28:49 on 11 August 2026 and the scraped results file at 01:08:55 on
12 August, both UTC as recorded in the manifest. The pre-registration says the scrape was about
a quarter complete and that none of its new data had been seen. File times cannot prove that.

## Old names

The pre-registration and the manifest use the names from the original working folder.

| Old name | In this repository |
|---|---|
| `scripts/field_cells.py` | `checks/field_cells.py` |
| `scripts/build_quote_extract.py` | `checks/build_quote_extract.py` |
| `scripts/unsettled_runners.py` | `checks/unsettled_runners.py` |
| `scripts/promo_backtest.py` | `part1_extra_places/promo_backtest.py` |
| `ev_cheltenham/promo_terms.py` | `eachway/promo_terms.py` |
| `ev_cheltenham/results_merge.py` | `eachway/results_merge.py` |
| `ev_cheltenham/fair_value.py` | `eachway/fair_value.py` |
| `opportunities.py` | Not included. It was an earlier scan for value offers |

Code has changed since the manifest was recorded. Of the files listed above, only
`eachway/fair_value.py` still matches its manifest hash. Other files named in the two documents
are not included here. They include the data files, which are not published.
