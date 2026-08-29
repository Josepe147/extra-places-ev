"""Bulk-pull The Racing API's historical racecards + bookmaker odds, one file per date.

WHY THIS EXISTS
---------------
`/v1/racecards/pro?date=YYYY-MM-DD` (Pro plan, 2 req/s) returns every UK/IRE racecard for a
date, and each runner carries an `odds[]` array of
`{bookmaker, fractional, decimal, ew_places, ew_denom, updated, history[]}`.
Per the endpoint's own description, historical racecards run from 2023-01-23.

The subscription is intended to be held for ONE MONTH. That single fact drives the design:

  * STORE RAW, PARSE LATER. Every payload is written to disk verbatim, gzipped, before any
    field is interpreted. If the parser turns out to be wrong in November, the raw JSON is
    still on disk and can be re-parsed; the API will not be there to re-ask. Never let a
    parsing decision made tonight become the only version of the data you keep.

  * RESUMABLE, IDEMPOTENT. A completed date is never re-fetched. Kill it, reboot, restart --
    it picks up where it stopped. The manifest is the record of what is genuinely on disk,
    written after the file is durable, not before.

  * SLOWER THAN THE LIMIT. 2 req/s is the ceiling; this sits below it. Finishing in 50
    minutes instead of 40 is irrelevant; getting throttled into ambiguous empty responses
    halfway through a one-month window is not.

    python data_pull/pull_racecards_pro.py                      # 2023-01-23 -> today
    python data_pull/pull_racecards_pro.py --start 2025-03-17
    python data_pull/pull_racecards_pro.py --dry-run            # show the plan, fetch nothing

    OUTPUT  data/live/racecards_pro/YYYY-MM-DD.json.gz   raw payloads, one file per date
            data/live/racecards_pro/_manifest.csv        date, races, runners, bytes, fetched_at

Run data_pull/verify_pull.py afterwards. Do not cancel the subscription until it passes.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:
    import requests
except ImportError:  # pragma: no cover
    sys.exit("pull_racecards_pro.py needs `requests`:  pip install requests")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ratelimit import SAFETY, AdaptiveLimiter, polite_get  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data" / "live" / "racecards_pro"
MANIFEST = DEST / "_manifest.csv"

RACECARDS_PRO = "https://api.theracingapi.com/v1/racecards/pro"

# The endpoint's documented start of tracking.
TRACKING_START = "2023-01-23"

DOCUMENTED_RPS = 2.0     # /v1/racecards/pro. _ratelimit halves this by default.
PAGE_LIMIT = 50
MAX_PAGES = 40           # ~2,000 races in a day would be absurd; guards against a skip bug
MANIFEST_FIELDS = ["date", "races", "runners", "bytes", "pages", "fetched_at"]


def daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def load_manifest() -> dict[str, dict]:
    if not MANIFEST.exists():
        return {}
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        return {row["date"]: row for row in csv.DictReader(fh)}


def append_manifest(row: dict) -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    new = not MANIFEST.exists()
    with MANIFEST.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=MANIFEST_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def fetch_date(session: requests.Session, limiter: AdaptiveLimiter, day: str) -> tuple[list[dict], int]:
    """Every racecard for `day`, following pagination. Returns (racecards, pages_fetched)."""
    racecards: list[dict] = []
    skip = pages = 0
    total: int | None = None

    while pages < MAX_PAGES:
        resp = polite_get(
            session, RACECARDS_PRO,
            [("date", day), ("region_codes", "gb"), ("region_codes", "ire"),
             ("limit", PAGE_LIMIT), ("skip", skip)],
            limiter,
        )
        if resp is None:      # 429: the limiter has slowed us and slept. Re-issue this page.
            continue

        payload = resp.json()
        page = payload.get("racecards") or []
        racecards.extend(page)
        pages += 1
        if total is None:
            total = payload.get("total")
        skip += PAGE_LIMIT
        if not page or (total is not None and len(racecards) >= total):
            break

    return racecards, pages


def write_day(day: str, racecards: list[dict], pages: int) -> dict:
    """Write gzipped raw JSON atomically, then return the manifest row."""
    DEST.mkdir(parents=True, exist_ok=True)
    path = DEST / f"{day}.json.gz"
    tmp = DEST / f"{day}.json.gz.tmp"

    blob = json.dumps({"date": day, "racecards": racecards}, separators=(",", ":")).encode()
    with gzip.open(tmp, "wb") as fh:
        fh.write(blob)
    tmp.replace(path)          # atomic: a killed process never leaves a half-written date

    return {
        "date": day,
        "races": len(racecards),
        "runners": sum(len(r.get("runners") or []) for r in racecards),
        "bytes": path.stat().st_size,
        "pages": pages,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--start", default=TRACKING_START, help=f"first date (default {TRACKING_START})")
    ap.add_argument("--end", default=date.today().isoformat(), help="last date (default today)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    ap.add_argument("--refetch", action="store_true", help="re-fetch dates already on disk")
    ap.add_argument("--rate", type=float, default=DOCUMENTED_RPS,
                    help=f"documented req/s to pace against (default {DOCUMENTED_RPS}); "
                         f"the limiter uses HALF this. Lower it if you ever see a 429.")
    args = ap.parse_args()

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    if start < date.fromisoformat(TRACKING_START):
        print(f"! {args.start} precedes documented tracking start {TRACKING_START}; "
              f"expect empty responses before then.", file=sys.stderr)

    manifest = load_manifest()
    days = [d.isoformat() for d in daterange(start, end)]
    todo = [d for d in days
            if args.refetch or d not in manifest or not (DEST / f"{d}.json.gz").exists()]

    effective = args.rate * SAFETY
    est = len(todo) * (1.0 / effective) * 1.6 / 60     # ~1.6 pages/day on average
    print(f"{len(days)} dates in range, {len(days) - len(todo)} already on disk, "
          f"{len(todo)} to fetch (~{est / 60:.1f} hours at {effective:.2f} req/s, "
          f"{SAFETY:.0%} of the documented {args.rate:.0f}/s).")
    print("Resumable: kill it any time, re-run, it skips what is already down.")
    print("⚠ Do not run another puller at the same time -- the limit is per account, "
          "the pacing is per process.")
    if args.dry_run or not todo:
        return

    user, pw = os.environ.get("RACING_API_USERNAME"), os.environ.get("RACING_API_PASSWORD")
    if not user or not pw:
        sys.exit("Set RACING_API_USERNAME and RACING_API_PASSWORD in the environment first.")

    session = requests.Session()
    session.auth = (user, pw)
    session.headers["User-Agent"] = "ev-racing-research/1.0 (personal quantitative research)"
    limiter = AdaptiveLimiter(args.rate, label="/v1/racecards/pro")

    races = runners = 0
    consecutive_failures = 0
    for i, day in enumerate(todo, 1):
        try:
            cards, pages = fetch_date(session, limiter, day)
            row = write_day(day, cards, pages)
            append_manifest(row)
            races += row["races"]
            runners += row["runners"]
            consecutive_failures = 0
            if i % 25 == 0 or row["races"] == 0:
                print(f"  [{i:5d}/{len(todo)}] {day}  {row['races']:3d} races  "
                      f"{row['runners']:4d} runners  (running total {races:,} / {runners:,})",
                      flush=True)
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001 -- a long unattended pull must not die on a timeout
            consecutive_failures += 1
            backoff = min(120, 5 * 2 ** min(consecutive_failures - 1, 4))
            print(f"  ! {day}: {type(e).__name__}: {e} "
                  f"(failure {consecutive_failures}, retrying later, sleeping {backoff}s)",
                  file=sys.stderr, flush=True)
            time.sleep(backoff)
            if consecutive_failures >= 12:
                print("  ! 12 consecutive failures -- stopping. Re-run to resume; nothing is lost.",
                      file=sys.stderr)
                break

    print(f"\nDone. {races:,} races, {runners:,} runners written to {DEST}")
    if limiter.count_429:
        print(f"⚠ Hit {limiter.count_429} rate limits during this run; finished at "
              f"{limiter.describe()}. Use --rate lower next time.")
    print("Next: python data_pull/verify_pull.py   -- do NOT cancel the subscription until it passes.")


if __name__ == "__main__":
    main()
