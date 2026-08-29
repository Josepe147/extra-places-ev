"""One settlement source from two: the Racing API results and the irishracing scrape.

WHY A MERGE IS NEEDED
=====================
Finishing positions come from two places and they do not overlap:

    2023-04-07 -> 2025-08-05   irishracing scrape   (the API caps /results at 12 months)
    2025-08-06 -> 2026-08-07   Racing API /results

Each covers what the other cannot, so the analysis needs both or it runs on a quarter of the
data. They disagree in three ways that all have to be reconciled:

  * **Horse identity.** The API keys runners by its own `horse_id`; the scrape carries
    irishracing's numeric id. Nothing links them, so the join is on race_id + normalised horse
    NAME, using the racecard archive (which carries the API's horse_id) as the bridge.
  * **Name format.** The archive writes "Malaita (GB)", the scrape "Malaita GB". Country
    suffixes, punctuation and case all differ.
  * **Position encoding.** Both use strings; non-finishers appear as PU/F/UR/BD and must map to
    None rather than to a number.

⚠ **The scrape INFERS finishing order from the order runners appear on the page.** The API
states `position` explicitly. That inference is unvalidated because the two windows do not
overlap by even one day -- to test it, re-run the scraper with `--start 2025-08-06 --end
2025-08-20` and compare. Until then the pre-August-2025 positions carry an assumption the
post-August-2025 positions do not, and any result that depends on the early period should say so.

WHAT IS EXCLUDED, AND WHY
=========================
Races where the parsed field size differs from the archive's by more than 2 are dropped. A small
difference is just non-runners; a large one means the URL landed on a different race, which is
the dangerous failure because it is silent and it corrupts settlement rather than removing it.
"""
from __future__ import annotations

import csv
import gzip
import json
import re
from functools import lru_cache
from pathlib import Path

from .promo_terms import parse_position

ROOT = Path(__file__).resolve().parents[1]
CARDS = ROOT / "data" / "live" / "racecards_pro"
API_RESULTS = ROOT / "data" / "live" / "results"
SCRAPED = ROOT / "data" / "processed" / "scraped_results.csv"

MAX_FIELD_DISAGREEMENT = 2


def norm_name(name: str) -> str:
    """'Malaita (GB)' and 'Malaita GB' both -> 'MALAITA'.

    Country suffixes are dropped whether bracketed or not; everything else is stripped to
    letters and digits. Two horses in one race normalising to the same string would be a
    collision -- `load_positions` counts those rather than letting them overwrite silently.
    """
    s = re.sub(r"\(.*?\)", " ", str(name or ""))
    s = re.sub(r"[^A-Za-z0-9 ]", " ", s).upper()
    parts = [p for p in s.split() if p]
    # trailing bare country codes, e.g. "MALAITA GB"
    if len(parts) > 1 and parts[-1] in {
        "GB", "IRE", "FR", "GER", "USA", "AUS", "NZ", "ITY", "SPA", "JPN",
        "CAN", "ARG", "BRZ", "SAF", "POL", "SWE", "DEN", "NOR", "CZE", "HUN",
        "TUR", "UAE", "IND", "CHI", "URU", "PER", "VEN", "BEL", "SWI", "NED",
    }:
        parts = parts[:-1]
    return "".join(parts)


@lru_cache(maxsize=1)
def _name_to_horse_id() -> dict:
    """(race_id, normalised name) -> archive horse_id, built from the racecard archive."""
    out = {}
    for fp in sorted(CARDS.glob("*.json.gz")):
        with gzip.open(fp, "rt") as fh:
            for race in json.load(fh).get("racecards", []):
                rid = race.get("race_id")
                for r in race.get("runners", []):
                    out[(rid, norm_name(r.get("horse")))] = r.get("horse_id")
    return out


def load_api_positions() -> dict:
    """race_id -> {horse_id: position or None}, from the Racing API."""
    out = {}
    for fp in sorted(API_RESULTS.glob("*.json.gz")):
        with gzip.open(fp, "rt") as fh:
            for race in json.load(fh).get("results", []):
                out[race.get("race_id")] = {
                    r.get("horse_id"): parse_position(r.get("position"))
                    for r in race.get("runners", [])
                }
    return out


def load_scraped_positions(max_field_disagreement: int = MAX_FIELD_DISAGREEMENT) -> tuple[dict, dict]:
    """race_id -> {horse_id: position or None}, from the scrape. Also returns a diagnostics dict."""
    if not SCRAPED.exists():
        return {}, {"missing_file": True}
    bridge = _name_to_horse_id()
    by_race: dict[str, dict] = {}
    drop_field, unmatched, collisions, seen_races = set(), 0, 0, set()
    rows = list(csv.DictReader(SCRAPED.open()))
    for r in rows:
        rid = r["race_id"]
        seen_races.add(rid)
        try:
            if abs(int(r["archive_field_size"]) - int(r["parsed_field_size"])) > max_field_disagreement:
                drop_field.add(rid)
                continue
        except (TypeError, ValueError):
            pass
        hid = bridge.get((rid, norm_name(r["horse_name"])))
        if hid is None:
            unmatched += 1
            continue
        d = by_race.setdefault(rid, {})
        if hid in d:
            collisions += 1
        d[hid] = parse_position(r["finish_pos"])
    for rid in drop_field:
        by_race.pop(rid, None)
    diag = {
        "rows": len(rows),
        "races_seen": len(seen_races),
        "races_kept": len(by_race),
        "races_dropped_field_mismatch": len(drop_field),
        "runners_unmatched_by_name": unmatched,
        "name_collisions": collisions,
    }
    return by_race, diag


SOURCE_CACHE = ROOT / "data" / "processed" / "merged_sources.json.gz"


def load_source_map(verbose: bool = False) -> dict:
    """race_id -> "api" | "scrape". Which settlement source actually supplied the positions.

    ⚠ WHY THIS IS NEEDED, added 11 Aug 2026 and committed to in PRE_REGISTRATION_2026-08-11.md.
    The two sources fail differently: the scrape joins on normalised horse NAME and drops what
    it cannot match (8.6% of 2023 runners), while the API keys on its own id and drops almost
    nothing. So "which source settled this race" is a real covariate, not bookkeeping -- any
    result whose cells have different source mixes has a bias gradient running through it.

    Derived from the API results directly rather than from the date boundary, because a boundary
    is an assumption and a key lookup is a fact.
    """
    api = load_api_positions()
    out = {rid: "api" for rid in api}
    # Read race_ids straight from the scrape CSV rather than calling
    # load_scraped_positions(), which builds the horse-name bridge over every racecard in the
    # archive -- 130 seconds to answer a question that needs one column of one file.
    if SCRAPED.exists():
        for r in csv.DictReader(SCRAPED.open(encoding="utf-8")):
            out.setdefault(r["race_id"], "scrape")
    if verbose:
        n_api = sum(1 for v in out.values() if v == "api")
        print(f"  settlement sources: {n_api:,} API, {len(out)-n_api:,} scrape")
    return out


CACHE = ROOT / "data" / "processed" / "merged_positions.json.gz"


def _cache_is_fresh() -> bool:
    """Cache is valid only if it is newer than every input it was built from."""
    if not CACHE.exists():
        return False
    t = CACHE.stat().st_mtime
    if SCRAPED.exists() and SCRAPED.stat().st_mtime > t:
        return False
    for d in (API_RESULTS, CARDS):
        for fp in d.glob("*.json.gz"):
            if fp.stat().st_mtime > t:
                return False
    return True


def load_positions(verbose: bool = False, use_cache: bool = True) -> dict:
    """Merged positions, cached to disk.

    Building the name bridge means reading every racecard in the archive, which takes minutes.
    The cache is invalidated by mtime against all three inputs, so a re-scrape or a re-pull
    rebuilds it automatically -- a cache that can go stale silently would be worse than none.
    """
    if use_cache and _cache_is_fresh():
        with gzip.open(CACHE, "rt") as fh:
            raw = json.load(fh)
        out = {rid: {h: (None if p is None else int(p)) for h, p in d.items()}
               for rid, d in raw.items()}
        if verbose:
            print(f"  merged positions (cached): {len(out):,} races")
        return out
    out = _build_positions(verbose=verbose)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(CACHE, "wt") as fh:
        json.dump(out, fh)
    return out


def _build_positions(verbose: bool = False) -> dict:
    """Merged race_id -> {horse_id: position}. The API wins any conflict.

    The API is preferred because it states position explicitly where the scrape infers it from
    page order. In practice the two windows do not currently overlap, so no conflict arises --
    but the precedence is set deliberately rather than by dict-update accident.
    """
    scraped, diag = load_scraped_positions()
    api = load_api_positions()
    merged = dict(scraped)
    overlap = set(merged) & set(api)
    merged.update(api)
    if verbose:
        print(f"  scraped races kept : {len(scraped):,}  "
              f"(dropped {diag.get('races_dropped_field_mismatch', 0)} on field mismatch, "
              f"{diag.get('runners_unmatched_by_name', 0)} runners unmatched by name)")
        print(f"  API races          : {len(api):,}")
        print(f"  overlap            : {len(overlap):,}")
        print(f"  merged total       : {len(merged):,}")
    return merged
