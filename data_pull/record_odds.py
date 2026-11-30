"""Record the bookmaker price path forward, minute by minute. THE ONLY WAY THIS DATA EXISTS.

    python data_pull/record_odds.py --selftest    # check credentials + schema, write nothing
    python data_pull/record_odds.py --once        # one poll, then stop
    python data_pull/record_odds.py               # run all day, this is the real mode

WHY
===
The project's central untested claim is that promotional each-way value is visible **before the
off, and therefore actionable**. Testing that needs a price *series*. The Racing API's
`odds[].history` array was expected to supply one -- `DATA_ACQUISITION_PLAN.md` lists it under
"what you are buying" -- and it does not. Measured 13 Aug 2026 over **1,612,102 odds entries**
dated after the stated 2025-03-17 start: 155 non-empty arrays, every one of length 1, each a
duplicate of the price already on the entry, and **zero arrays anywhere with more than one point**.
It is a live-only field, stripped once a race runs. This was first established on 7 Aug 2026.

A market survey in August 2026 established the series cannot be bought either:

  - Timeform state plainly there are no bookmaker prices in their API.
  - Smartform's only bookmaker fields are the morning forecast and the SP.
  - the-odds-api.com does not carry horse racing.
  - At The Races displays exactly this data and sells no export of it.
  - Oddsmagnet sells the right shape at GBP 100/week, without bet365, Sky Bet, Paddy Power,
    Coral or Ladbrokes, and with undisclosed archive depth.

**So the dataset gets built, not bought, and it only ever starts from the day this runs.**
Nothing recorded today can be recovered tomorrow at any price.

WHAT CHANGED FROM THE PREVIOUS VERSION OF THIS FILE (rewritten 13 Aug 2026)
==========================================================================
The old version targeted `/racecards/standard` with field names guessed from client-rendered
docs, and its docstring said so. The real schema is now known exactly, from 39,987 races on disk.
Four substantive fixes:

  1. 🔴 **It did not record each-way terms.** `FIELDNAMES` had price and no `ew_places` or
     `ew_denom`. The entire project is about promotional extra places, so the old recorder would
     have produced a year of data that could not answer the question it was built for.
  2. Endpoint corrected to `/v1/racecards/pro?date=`, the one proven by the bulk pull.
  3. **Raw payloads are now stored** as well as the change log. The project's own design rule is
     store raw, parse later: a parsing decision made tonight must never become the only version
     of data that cannot be re-fetched. The change log is a convenience, not the archive.
  4. Polls are paced to the card. Every 3 minutes when a race is close, every 15 when not --
     the provider refreshes today's odds every 3 minutes, so faster gains nothing and only
     spends rate limit.

RATE LIMITS -- THE HARD-WON LESSON
==================================
A 429 landed after four calls while running at 0.5 req/s against a documented ceiling of 2.
The published limit is not the binding one. This polls once per 3 minutes (≈0.006 req/s,
roughly 1/300th of the ceiling) and still routes every request through `_ratelimit.py`.
⚠ Never run this at the same time as another script. The limit is per account; the pacing is
per process.

OUTPUT
======
    data/live/odds_recorder/raw/YYYY-MM-DD/HHMMSS.json.gz   raw payloads, verbatim
    data/live/odds_recorder/changes/YYYY-MM-DD.csv          append-only change log
    data/live/odds_recorder/state/YYYY-MM-DD.json           last-seen, for crash resume
    logs/recorder_YYYY-MM-DD.log

LIVE ALERTS
===========
If a notification channel is configured, `live_value.py` is called after every poll and pushes
when a race inside the last 30 minutes clears the bar. It is wrapped so it can never interrupt
recording. See RECORDER_SETUP.md. Off by default; configure NTFY_TOPIC to turn it on.

Disk: roughly 30-40 MB/day raw, so about 1 GB a month. The change log is far smaller.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit("record_odds.py needs `requests`:  pip install requests")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ratelimit import AdaptiveLimiter, polite_get  # noqa: E402

# Optional. If it will not import, recording continues without alerts -- the price path is
# irreplaceable and a notification is not, so alerting is never allowed to be load-bearing.
sys.path.append(str(Path(__file__).resolve().parents[1] / "part2_live_prices"))
try:
    import live_value
    ALERT_IMPORT_ERROR = ""
except Exception as exc:                                                # pragma: no cover
    live_value = None
    ALERT_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data" / "live" / "odds_recorder"
RAW, CHANGES, STATE = BASE / "raw", BASE / "changes", BASE / "state"
LOGS = ROOT / "logs"
RACECARDS_PRO = "https://api.theracingapi.com/v1/racecards/pro"

FIELDNAMES = [
    "observed_at",      # when WE saw it, UTC. Not when the book changed it.
    "secs_to_off",      # positive before the off. The analysis window is the positive side.
    "race_id", "course", "region", "off_dt", "race_name", "race_class", "pattern",
    "prize", "field_size", "is_handicap",
    "horse_id", "horse",
    "bookmaker", "decimal", "fractional",
    "ew_places", "ew_denom",   # 🔴 the columns the old version was missing
    "updated",          # the provider's own stamp. Bare string; established as UTC.
    "change",           # new | price | terms | both
]


def keep_awake(on: bool = True) -> str:
    """Stop Windows sleeping while we are recording. No-op elsewhere.

    ⚠ This is the failure mode most likely to silently ruin a day's data: Task Scheduler will
    happily WAKE the machine at 10:30 and then let it sleep again at 15:00, and you find out
    three days later. Telling the user to change their power plan is a worse fix than just
    holding the system awake for as long as the recorder runs.

    ES_CONTINUOUS | ES_SYSTEM_REQUIRED holds the SYSTEM awake and deliberately does NOT include
    ES_DISPLAY_REQUIRED -- the screen is free to switch off, which is what you want on a laptop
    left plugged in all afternoon. The state is released on exit, so nothing is left changed.
    """
    if not sys.platform.startswith("win"):
        return "not Windows, no sleep lock needed"
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED) if on else ES_CONTINUOUS
        if ctypes.windll.kernel32.SetThreadExecutionState(flags) == 0:
            return "⚠ could not set the sleep lock -- check the power plan manually"
        return "sleep lock ON (display may still switch off)" if on else "sleep lock released"
    except Exception as exc:
        return f"⚠ sleep lock unavailable ({exc}) -- check the power plan manually"


_LOCK_FH = None          # module-level: the OS releases this if we crash, which is the point


def claim_single_instance() -> str:
    """Refuse to start if another recorder is already running. Returns a status line.

    🔴 Observed live on 17 Aug: two copies were polling the same account, one on the 3-minute
    cadence and a second started by hand. The API rate limit is per ACCOUNT and the pacing is
    per PROCESS, so a duplicate silently halves the headroom -- and the 429 on 6 Aug already
    showed the documented ceiling is not the binding one. `MultipleInstances IgnoreNew` on the
    scheduled task only covers copies the scheduler starts; this covers double-clicking the .bat.

    Uses an OS advisory lock rather than a PID file, because the kernel drops the lock when the
    process dies. A PID file survives a crash and locks you out of your own recorder.
    """
    global _LOCK_FH
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / "recorder.lock"
    try:
        _LOCK_FH = open(path, "a+")
        if sys.platform.startswith("win"):
            import msvcrt
            msvcrt.locking(_LOCK_FH.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(_LOCK_FH.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        _LOCK_FH = None
        sys.exit(
            "\n  🔴 ANOTHER RECORDER IS ALREADY RUNNING. This one is exiting.\n\n"
            "     Two copies share one rate limit and record the same rows twice.\n"
            "     If you think that is wrong, close every recorder window, then check:\n"
            "         schtasks /query /tn \"EV Odds Recorder\" /v /fo list\n"
            "     and stop the scheduled run with:\n"
            "         schtasks /end /tn \"EV Odds Recorder\"\n"
        )
    except Exception as exc:          # a lock we cannot take must never block recording
        _LOCK_FH = None
        return f"⚠ single-instance check unavailable ({exc}) -- continuing"
    _LOCK_FH.seek(0)
    _LOCK_FH.truncate()
    _LOCK_FH.write(f"pid {os.getpid()} started {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z\n")
    _LOCK_FH.flush()
    return f"single instance confirmed (pid {os.getpid()})"


def log(msg: str, day: str) -> None:
    line = f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}  {msg}"
    print(line, flush=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    with (LOGS / f"recorder_{day}.log").open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def credentials() -> tuple[str, str]:
    u, p = os.environ.get("RACING_API_USERNAME"), os.environ.get("RACING_API_PASSWORD")
    if not (u and p):
        env = ROOT / ".env"                      # same file the bulk pull uses
        if env.exists():
            for raw in env.read_text(encoding="utf-8").splitlines():
                raw = raw.strip()
                if not raw or raw.startswith("#") or "=" not in raw:
                    continue
                k, v = raw.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            u, p = os.environ.get("RACING_API_USERNAME"), os.environ.get("RACING_API_PASSWORD")
    if not (u and p):
        sys.exit("No credentials. Set RACING_API_USERNAME / RACING_API_PASSWORD, or put them "
                 "in the repo root .env (see .env.example).")
    return u, p


def fetch(session, limiter, day: str) -> list[dict]:
    """Every UK/IRE racecard for `day`, following pagination. Same call as the bulk pull."""
    out, skip = [], 0
    while True:
        r = polite_get(session, RACECARDS_PRO, [("date", day), ("region_codes", "gb"),
                                                ("region_codes", "ire"), ("skip", skip),
                                                ("limit", 50)], limiter)
        cards = (r.json() or {}).get("racecards") or []
        out.extend(cards)
        if len(cards) < 50:
            return out
        skip += 50


def is_handicap(race: dict) -> bool:
    txt = f"{race.get('race_name') or ''} {race.get('type') or ''}".lower()
    return "handicap" in txt


def off_dt(race: dict):
    try:
        return datetime.fromisoformat(race["off_dt"])
    except Exception:
        return None


def flatten(cards: list[dict], observed):
    """(key, row) for every (race, runner, bookmaker) quote in the payload.

    ADAPTER. Everything provider-specific lives here and in fetch(). Field names verified
    against 39,987 races already on disk, not guessed.
    """
    for race in cards:
        if race.get("is_abandoned"):
            continue
        odt = off_dt(race)
        secs = int((odt - observed).total_seconds()) if odt else ""
        base = {
            "race_id": race.get("race_id"), "course": race.get("course"),
            "region": race.get("region"),
            "off_dt": race.get("off_dt"), "race_name": race.get("race_name"),
            "race_class": race.get("race_class"), "pattern": race.get("pattern"),
            "prize": race.get("prize"), "field_size": race.get("field_size"),
            "is_handicap": int(is_handicap(race)), "secs_to_off": secs,
        }
        for runner in race.get("runners") or []:
            if str(runner.get("jockey", "")).upper() == "NON-RUNNER":
                continue
            for e in runner.get("odds") or []:
                key = f"{race.get('race_id')}|{runner.get('horse_id')}|{e.get('bookmaker')}"
                yield key, {
                    **base,
                    "horse_id": runner.get("horse_id"), "horse": runner.get("horse"),
                    "bookmaker": e.get("bookmaker"),
                    "decimal": e.get("decimal"), "fractional": e.get("fractional"),
                    "ew_places": e.get("ew_places"), "ew_denom": e.get("ew_denom"),
                    "updated": e.get("updated"),
                }


def classify(prev: dict | None, row: dict) -> str | None:
    """What changed since we last saw this quote? None means nothing did -- do not write it."""
    if prev is None:
        return "new"
    price = prev.get("decimal") != row["decimal"]
    terms = (prev.get("ew_places") != row["ew_places"]
             or prev.get("ew_denom") != row["ew_denom"])
    if price and terms:
        return "both"
    if price:
        return "price"
    if terms:
        return "terms"
    return None


def selftest(cards: list[dict]) -> bool:
    """Would a long run of this be worth anything? Answer before trusting it, not after."""
    n_races = len(cards)
    quotes = with_ew = 0
    seen_books, ew_counts = set(), set()
    exchange = 0
    for race in cards:
        for runner in race.get("runners") or []:
            for e in runner.get("odds") or []:
                quotes += 1
                seen_books.add(e.get("bookmaker"))
                if e.get("bookmaker") == "Betfair Exchange":
                    exchange += 1
                if e.get("ew_places"):
                    with_ew += 1
                    ew_counts.add(e.get("ew_places"))
    print()
    print("  " + "=" * 70)
    print("  SELF-TEST")
    print("  " + "=" * 70)
    print(f"  racecards returned          : {n_races}")
    print(f"  bookmaker quotes            : {quotes:,}")
    print(f"  distinct bookmakers         : {len(seen_books)}")
    print(f"  quotes carrying ew_places   : {with_ew:,} "
          f"({100 * with_ew / quotes if quotes else 0:.1f}%)")
    print(f"  distinct ew_places values   : {sorted(ew_counts)}")
    print(f"  Betfair Exchange quotes     : {exchange:,}  "
          f"{'<- the reference price is present' if exchange else '<- MISSING'}")
    ok = n_races > 0 and quotes > 0 and with_ew > 0 and len(ew_counts) > 1 and exchange > 0
    print()
    if ok:
        print("  ✅ PASS. Odds, per-bookmaker each-way terms and the exchange price are all")
        print("     present, and ew_places VARIES between books -- which is the whole project.")
    else:
        print("  🔴 FAIL. Do not trust a long run until this passes.")
        if not quotes:
            print("     No quotes at all. Wrong plan, or no racing today.")
        elif not with_ew:
            print("     No each-way terms. This plan cannot answer the question.")
        elif len(ew_counts) <= 1:
            print("     ew_places never varies -- rule-derived standard terms only, no promos.")
        elif not exchange:
            print("     No Betfair Exchange entry, so there is no reference price.")
    print("  " + "=" * 70)
    return ok


def poll(session, limiter, day: str, state: dict, dump: bool) -> tuple[int, int, list[dict]]:
    observed = datetime.now(timezone.utc)
    cards = fetch(session, limiter, day)

    # 1. RAW FIRST, ALWAYS. Store raw, parse later -- this payload cannot be re-fetched.
    rawdir = RAW / day
    rawdir.mkdir(parents=True, exist_ok=True)
    tmp = rawdir / f"{observed:%H%M%S}.json.gz.tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump({"observed_at": observed.isoformat(), "racecards": cards}, fh)
    tmp.replace(rawdir / f"{observed:%H%M%S}.json.gz")

    # 2. Then the convenience layer.
    CHANGES.mkdir(parents=True, exist_ok=True)
    path = CHANGES / f"{day}.csv"
    new_file = not path.exists()
    written = seen = 0
    with path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDNAMES)
        if new_file:
            w.writeheader()
        for key, row in flatten(cards, observed):
            seen += 1
            kind = classify(state.get(key), row)
            if kind is None:
                continue
            row["observed_at"] = observed.isoformat()
            row["change"] = kind
            w.writerow(row)
            state[key] = {"decimal": row["decimal"], "ew_places": row["ew_places"],
                          "ew_denom": row["ew_denom"]}
            written += 1

    STATE.mkdir(parents=True, exist_ok=True)
    st = STATE / f"{day}.json"
    stmp = st.with_suffix(".json.tmp")
    stmp.write_text(json.dumps(state), encoding="utf-8")
    stmp.replace(st)

    if dump:
        (BASE / "raw_sample.json").write_text(json.dumps(cards[:2], indent=2), encoding="utf-8")
    return seen, written, cards


def next_sleep(cards: list[dict], close: int, far: int, window_min: int) -> tuple[float, str]:
    """Poll fast when a race is close, slowly when none is. Saves rate limit and disk."""
    now = datetime.now(timezone.utc)
    ahead = [d for d in (off_dt(r) for r in cards) if d and d > now]
    if not ahead:
        return far, "no races ahead today"
    mins = (min(ahead) - now).total_seconds() / 60
    if mins <= window_min:
        return close, f"next race in {mins:.0f} min"
    return far, f"next race in {mins:.0f} min, idling"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=int, default=180,
                    help="seconds between polls when a race is close. The provider refreshes "
                         "today's odds every 3 minutes, so below 180 gains nothing.")
    ap.add_argument("--idle-interval", type=int, default=900)
    ap.add_argument("--window", type=int, default=90,
                    help="minutes before the next race at which fast polling starts")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="one poll, diagnostics, no writing")
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--rate", type=float, default=2.0, help="documented req/s for this endpoint")
    ap.add_argument("--no-alerts", action="store_true",
                    help="record only. Alerting is off anyway unless a channel is configured.")
    a = ap.parse_args()

    user, pw = credentials()
    session = requests.Session()
    session.auth = (user, pw)
    session.headers["User-Agent"] = "ev-racing-research/1.0 (personal quantitative research)"
    limiter = AdaptiveLimiter(a.rate, label="/v1/racecards/pro")

    if a.selftest:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        print(f"  polling {day} ...")
        try:
            cards = fetch(session, limiter, day)
        except Exception as exc:
            sys.exit(f"  🔴 request failed: {exc}\n     If this is a 401, the subscription has "
                     f"lapsed or the credentials are wrong.")
        sys.exit(0 if selftest(cards) else 1)

    print(f"  {claim_single_instance()}")     # exits here if a copy is already running
    print(f"  {keep_awake(True)}")
    if ALERT_IMPORT_ERROR and not a.no_alerts:
        print(f"  ⚠ alerts are OFF, live_value did not import ({ALERT_IMPORT_ERROR})")
    try:
        _run_loop(a, session, limiter)
    finally:
        print(f"  {keep_awake(False)}")


def _run_loop(a, session, limiter) -> None:
    day = None
    state: dict = {}
    cards: list[dict] = []          # last good card list, so a failed poll keeps its pacing
    while True:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != day:                       # new day: load any state, so a crash resumes
            day = today
            st = STATE / f"{day}.json"
            state = json.loads(st.read_text(encoding="utf-8")) if st.exists() else {}
            log(f"=== {day} === resuming with {len(state):,} known quotes", day)
        try:
            seen, written, cards = poll(session, limiter, day, state, a.dump)
            log(f"polled: {len(cards)} races, {seen:,} quotes, {written:,} changes written", day)
            if live_value is not None and not a.no_alerts:
                for line in live_value.check(cards):        # cannot raise; see its docstring
                    log(line, day)
        except KeyboardInterrupt:
            log("stopped by user", day)
            return
        except Exception as exc:
            # An unattended recorder that exits on the first timeout collects nothing.
            #
            # 🔴 Deliberately do NOT clear `cards`. Observed live on 17 Aug: one transient
            # RemoteDisconnected emptied the card list, next_sleep() then saw no races ahead
            # and idled for 900s -- a 15-minute hole punched in the data, and the failure is
            # most likely under load, i.e. exactly inside the last half hour that matters.
            # Keeping the stale list means a blip costs one poll, not fifteen minutes.
            log(f"⚠ poll failed ({type(exc).__name__}: {exc}) -- retrying next cycle "
                f"(pacing from the last good card list)", day)
        if a.once:
            return
        secs, why = next_sleep(cards, a.interval, a.idle_interval, a.window)
        log(f"sleeping {secs}s -- {why}", day)
        try:
            time.sleep(secs)
        except KeyboardInterrupt:
            log("stopped by user", day)
            return


if __name__ == "__main__":
    main()
