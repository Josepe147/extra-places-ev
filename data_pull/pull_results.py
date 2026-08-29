"""Pull settled results -- finishing positions and industry SP -- from The Racing API.

WHY THIS MATTERS MORE THAN IT LOOKS
-----------------------------------
Settling a +2-places each-way bet needs finishing positions 5 and 6. Betfair pays at most
4 places, so the exchange cannot supply them at any price. Until now the only source in this
repo was an irishracing scraper (not shipped here), which scrapes irishracing and *infers* finishing order from
the order runners appear in the page -- an assumption so load-bearing that a whole permutation
test exists to defend it.

`/v1/results` returns `position` as an explicit field, plus `sp` / `sp_dec` (industry SP) and
`bsp`. That is a strictly better source: no inference, no page-order assumption, and the
bookmaker SP arrives in the same row instead of from a second scrape.

    Min. required plan: Standard -- so it is INCLUDED in the Pro month, no extra cost.
    Coverage:          the last 12 months only.
    Rate limit:        5 requests per second.

The 12-month cap is the catch. A £499 one-time add-on removes it; this repo deliberately does
not buy it, because `fetch_results_scrape.py` covers the older window free. Use this script
for the recent window, that one for the rest, and cross-check them on the overlap -- if the
scraper's inferred order matches the API's explicit `position` across thousands of races, the
inference is validated far better than by any permutation test.

    python data_pull/pull_results.py                     # last 12 months, GB + IRE
    python data_pull/pull_results.py --start 2025-08-06 --end 2026-08-06
    python data_pull/pull_results.py --dry-run

    OUTPUT  data/live/results/YYYY-MM.json.gz   raw payloads, one file per month
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:
    import requests
except ImportError:  # pragma: no cover
    sys.exit("pull_results.py needs `requests`:  pip install requests")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ratelimit import AdaptiveLimiter, polite_get  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data" / "live" / "results"
RESULTS = "https://api.theracingapi.com/v1/results"

DOCUMENTED_RPS = 5.0     # /v1/results. _ratelimit halves this by default.
PAGE_LIMIT = 50
MAX_PAGES = 400          # a month of UK+IRE is ~1,100 races -> ~22 pages; this is slack


def months(start: date, end: date):
    d = date(start.year, start.month, 1)
    while d <= end:
        nxt = date(d.year + (d.month == 12), (d.month % 12) + 1, 1)
        yield max(d, start), min(nxt - timedelta(days=1), end)
        d = nxt


def fetch_window(session: requests.Session, limiter: AdaptiveLimiter,
                 a: date, b: date) -> list[dict]:
    out: list[dict] = []
    skip = pages = 0
    while pages < MAX_PAGES:
        resp = polite_get(
            session, RESULTS,
            [("start_date", a.isoformat()), ("end_date", b.isoformat()),
             ("region", "gb"), ("region", "ire"),
             ("limit", PAGE_LIMIT), ("skip", skip)],
            limiter,
        )
        if resp is None:      # 429: limiter slowed us and slept. Re-issue this page.
            continue

        payload = resp.json()
        page = payload.get("results") or payload.get("races") or []
        out.extend(page)
        pages += 1
        total = payload.get("total")
        skip += PAGE_LIMIT
        if not page or (total is not None and len(out) >= total):
            break
    return out


def main() -> None:
    today = date.today()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--start", default=(today - timedelta(days=364)).isoformat())
    ap.add_argument("--end", default=today.isoformat())
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rate", type=float, default=DOCUMENTED_RPS,
                    help=f"documented req/s (default {DOCUMENTED_RPS}); limiter uses HALF this")
    args = ap.parse_args()

    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    if start < today - timedelta(days=366):
        print("! Requested start is beyond the 12-month window. Those months will come back "
              "empty unless the £499 historical add-on is active; use "
              "the older scrape path (not shipped in this repo) for the older period instead.", file=sys.stderr)

    windows = [(a, b) for a, b in months(start, end)
               if not (DEST / f"{a:%Y-%m}.json.gz").exists()]
    print(f"{len(windows)} months to fetch ({start} -> {end}).")
    if args.dry_run or not windows:
        return

    user, pw = os.environ.get("RACING_API_USERNAME"), os.environ.get("RACING_API_PASSWORD")
    if not user or not pw:
        sys.exit("Set RACING_API_USERNAME and RACING_API_PASSWORD in the environment first.")

    session = requests.Session()
    session.auth = (user, pw)
    session.headers["User-Agent"] = "ev-racing-research/1.0 (personal quantitative research)"

    limiter = AdaptiveLimiter(args.rate, label="/v1/results")
    print(f"Pacing at {args.rate * 0.5:.2f} req/s (half the documented {args.rate:.0f}/s). "
          f"⚠ Do not run another puller concurrently.")

    DEST.mkdir(parents=True, exist_ok=True)
    total_races = 0
    for a, b in windows:
        try:
            races = fetch_window(session, limiter, a, b)
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            print(f"  ! {a:%Y-%m}: {type(e).__name__}: {e} -- skipped, re-run to retry",
                  file=sys.stderr)
            continue

        path = DEST / f"{a:%Y-%m}.json.gz"
        tmp = path.with_suffix(".gz.tmp")
        with gzip.open(tmp, "wb") as fh:
            fh.write(json.dumps({"start": a.isoformat(), "end": b.isoformat(),
                                 "fetched_at": datetime.now(timezone.utc).isoformat(),
                                 "results": races}, separators=(",", ":")).encode())
        tmp.replace(path)

        with_pos = sum(1 for r in races
                       for run in (r.get("runners") or []) if str(run.get("position") or "").strip())
        total_races += len(races)
        print(f"  {a:%Y-%m}  {len(races):5d} races  {with_pos:6d} runners with a position",
              flush=True)
        if races and not with_pos:
            print("    ! positions came back blank -- inspect the raw file before relying on it.",
                  file=sys.stderr)

    print(f"\nDone. {total_races:,} races -> {DEST}")


if __name__ == "__main__":
    main()
