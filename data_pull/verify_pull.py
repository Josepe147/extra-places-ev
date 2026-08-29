"""Audit the pulled racecard archive BEFORE the subscription is cancelled.

WHY THIS EXISTS
---------------
The subscription is held for one month. After it lapses, a gap in the archive cannot be
filled at any price. So the question "did the pull actually work?" has to be answered while
the answer is still actionable -- which means before cancelling, not when the analysis
starts in November.

This is deliberately suspicious of the pull rather than trusting its own manifest. It opens
every file, and it checks the things that fail silently:

  * dates missing entirely, or present but empty
  * days with implausibly few races (a truncated page looks exactly like a quiet Monday)
  * runners with no odds, and races with no runners
  * whether each-way terms and price history are actually present, by year
  * whether ew_places ever varies between bookmakers -- the promotional-terms check that
    the whole Tier 2 question depends on

Racing has genuinely quiet days and genuine blank days (Christmas, abandoned meetings), so a
zero is reported rather than treated as failure. What matters is the pattern.

    python scripts/verify_pull.py
    python scripts/verify_pull.py --start 2025-03-17
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data" / "live" / "racecards_pro"

# UK+IRE ran 13,015 races in 2025 (GB 10,123 + IRE 2,892, from the provider's data-coverage
# page), i.e. ~36/day. Days below this are flagged for eyeballing, not failed.
LOW_RACE_DAY = 8


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def is_handicap(race: dict) -> bool:
    name = (race.get("race_name") or "").lower()
    return "handicap" in name or "h'cap" in name or bool((race.get("rating_band") or "").strip())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    args = ap.parse_args()

    if not DEST.exists():
        sys.exit(f"No archive at {DEST} -- run scripts/pull_racecards_pro.py first.")

    files = sorted(DEST.glob("*.json.gz"))
    if not files:
        sys.exit(f"No .json.gz files in {DEST}.")

    first = args.start or files[0].name[:10]
    last = args.end or files[-1].name[:10]
    d0, d1 = date.fromisoformat(first), date.fromisoformat(last)

    present, empty_days, low_days, unreadable = set(), [], [], []
    per_year = defaultdict(lambda: {"races": 0, "runners": 0, "with_odds": 0,
                                    "with_history": 0, "with_ew": 0, "books": Counter()})
    promo_examples = []
    total_bytes = 0

    for path in files:
        day = path.name[:10]
        if not (first <= day <= last):
            continue
        try:
            with gzip.open(path, "rb") as fh:
                payload = json.loads(fh.read())
        except Exception as e:  # noqa: BLE001
            unreadable.append((day, f"{type(e).__name__}: {e}"))
            continue

        present.add(day)
        total_bytes += path.stat().st_size
        cards = payload.get("racecards") or []
        year = day[:4]
        agg = per_year[year]

        if not cards:
            empty_days.append(day)
            continue
        if len(cards) < LOW_RACE_DAY:
            low_days.append((day, len(cards)))

        agg["races"] += len(cards)
        for race in cards:
            runners = race.get("runners") or []
            agg["runners"] += len(runners)
            field = _int(race.get("field_size"))
            ew_seen = defaultdict(set)

            for runner in runners:
                odds = runner.get("odds") or []
                if odds:
                    agg["with_odds"] += 1
                if any(b.get("history") for b in odds):
                    agg["with_history"] += 1
                if any(str(b.get("ew_places") or "").strip() for b in odds):
                    agg["with_ew"] += 1
                for book in odds:
                    agg["books"][book.get("bookmaker") or "?"] += 1
                    places = str(book.get("ew_places") or "").strip()
                    if places:
                        ew_seen[places].add(book.get("bookmaker") or "?")

            if field and field >= 16 and is_handicap(race) and len(ew_seen) > 1:
                if len(promo_examples) < 5:
                    promo_examples.append(
                        (day, race.get("race_name", "?"), field,
                         {p: sorted(b) for p, b in ew_seen.items()}))

    expected = {(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)}
    missing = sorted(expected - present)

    # ---- report -------------------------------------------------------------
    print(f"{'=' * 74}\nARCHIVE AUDIT   {first} -> {last}\n{'=' * 74}")
    print(f"files on disk        : {len(present):,} of {len(expected):,} dates "
          f"({total_bytes / 1e9:.2f} GB)")
    print(f"missing dates        : {len(missing)}")
    print(f"empty (0 racecards)  : {len(empty_days)}")
    print(f"low (<{LOW_RACE_DAY} racecards)   : {len(low_days)}")
    print(f"unreadable files     : {len(unreadable)}")

    print(f"\n{'year':6s} {'races':>8s} {'runners':>9s} {'w/odds':>9s} {'w/ew':>9s} "
          f"{'w/history':>10s} {'books':>6s}")
    for year in sorted(per_year):
        a = per_year[year]
        r = max(a["runners"], 1)
        print(f"{year:6s} {a['races']:8,d} {a['runners']:9,d} "
              f"{100 * a['with_odds'] / r:8.1f}% {100 * a['with_ew'] / r:8.1f}% "
              f"{100 * a['with_history'] / r:9.1f}% {len(a['books']):6d}")

    if missing:
        print(f"\nMISSING DATES (first 20): {', '.join(missing[:20])}"
              f"{' ...' if len(missing) > 20 else ''}")
        print("  -> re-run pull_racecards_pro.py; it only fetches what is absent.")
    if unreadable:
        print("\nUNREADABLE:")
        for day, err in unreadable[:10]:
            print(f"  {day}  {err}")
        print("  -> delete those files and re-run the puller to refetch them.")
    if low_days:
        shown = ", ".join(f"{d}({n})" for d, n in low_days[:12])
        print(f"\nLOW-RACE DAYS (eyeball, often genuine): {shown}"
              f"{' ...' if len(low_days) > 12 else ''}")

    print(f"\n{'=' * 74}\nPROMOTIONAL TERMS CHECK\n{'=' * 74}")
    if promo_examples:
        print("ew_places varies between bookmakers on big-field handicaps -- extra-place")
        print("promotions ARE recorded in this archive. Examples:")
        for day, name, field, seen in promo_examples:
            print(f"\n  {day}  {name[:52]}  (field {field})")
            for places in sorted(seen, key=lambda x: _int(x) or 0):
                books = seen[places]
                print(f"    ew_places={places:>2}  x{len(books):2d}  {', '.join(books[:6])}"
                      f"{' ...' if len(books) > 6 else ''}")
    else:
        print("!! ew_places NEVER varies between bookmakers on any 16+ runner handicap.")
        print("   The archive records standard rule-derived terms only, and the extra-place")
        print("   question cannot be answered from it. Say so plainly rather than working")
        print("   around it -- and cancel inside the first month.")

    ok = not missing and not unreadable
    print(f"\n{'=' * 74}")
    print("VERDICT: archive complete -- safe to cancel the subscription."
          if ok else
          "VERDICT: NOT COMPLETE -- do not cancel yet. Re-run the puller, then re-run this.")


if __name__ == "__main__":
    main()
