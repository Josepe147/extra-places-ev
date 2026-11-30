"""Live value detection and alerting, driven by the recorder's polls.

    set NTFY_TOPIC=some-long-private-string      (then install the ntfy app, subscribe)
    python data_pull/record_odds.py                         alerts now fire

    python part2_live_prices/live_value.py --test           send a test notification, nothing else
    python part2_live_prices/live_value.py --replay 2026-08-17   what WOULD have fired, from raw payloads

WHAT IT DOES
============
After each poll the recorder hands the payload here. For every race inside the alert window this
computes each-way EV per (runner, bookmaker) exactly as `backtest.py` does -- exchange
price, de-overround, Plackett-Luce top-k, `offer_ev` -- and pushes a notification when a race
clears the bar.

🔴 DESIGN RULE: THIS MODULE MUST NEVER BE ABLE TO BREAK THE RECORDER.
The price path cannot be re-fetched; a missed notification can. Every entry point is wrapped by
the caller in try/except, this module raises nothing outward, and it writes no state the recorder
depends on. If alerting dies, recording continues.

THE BAR, AND WHY IT IS SET WHERE IT IS
======================================
Three conditions, all from the project's own measurements rather than taste:

  1. **Major races only.** This is not a preference, it is the finding. On ordinary races the
     modelled EV overshoots realised return by +4.5pp at threshold 0 rising to +25.9pp at
     threshold 0.20 -- textbook winner's curse, selecting on estimation error. On Class 1-2 and
     on prize >= £20k the same gap is roughly ZERO at every threshold. The exchange market is
     deep enough on those races that the EV estimate means what it says.
     Source: STRATEGY_BACKTEST_2026-08-13.md, the `gap` column.

  2. **A complete book.** Normalising over a partial book inflates every remaining runner's
     probability, which manufactures value that is not there. Every runner needs a fair price
     from enough sources. A race where any runner lacks one is skipped, never patched.

  3. **Race-level, not runner-level.** Joseph asked for "a race with a lot of value", and a
     single marginal runner is noise. Default: two or more runners above +10%, OR any single
     runner above +20%.

⚠ WHAT THE EVIDENCE DOES AND DOES NOT SUPPORT. Say this to yourself before acting on a ping.
In sample the selection rule returns +10.20% [+3.22, +17.98] against a bet-everything control of
-4.10%. **Out of sample it is -0.65% on 463 bets with an interval nearly thirty points wide --
which is no answer at all.** So these alerts flag *what the rule would pick*, and the rule is
demonstrably better than betting everything and NOT demonstrably profitable. Treat a ping as a
prompt to look, not as a signal to stake.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eachway.fair_price_v2 import (
    MAX_OVERROUND_ALL,
    SANITY_EV,
    all_source_price,
    normalise_power,
    overround,
)
from eachway.fair_value import offer_ev, topk_probabilities
from eachway.promo_terms import parse_quotes

ROOT = Path(__file__).resolve().parents[1]
SENT = ROOT / "data" / "live" / "odds_recorder" / "alerts_sent.json"
LOGF = ROOT / "logs"


def _load_env() -> None:
    """Read .env BEFORE the constants below are evaluated.

    ⚠ This has to happen at import time, not in main(). The thresholds and NTFY_TOPIC are
    module-level, and record_odds.py imports this module before it loads .env itself -- so
    without this the configuration would be silently ignored and the only symptom would be
    alerts never arriving. Caught before shipping, by reading the import order rather than
    by waiting for a quiet phone.
    """
    env = ROOT / ".env"
    if not env.exists():
        return
    try:
        for raw in env.read_text(encoding="utf-8").splitlines():
            raw = raw.strip()
            if not raw or raw.startswith("#") or "=" not in raw:
                continue
            k, v = raw.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except Exception:
        pass


_load_env()

# --- the bar -----------------------------------------------------------------
MIN_EV = float(os.environ.get("ALERT_MIN_EV", "0.10"))       # a runner qualifies above this
MIN_RUNNERS = int(os.environ.get("ALERT_MIN_RUNNERS", "2"))  # this many qualifiers fires it
SOLO_EV = float(os.environ.get("ALERT_SOLO_EV", "0.20"))     # or one runner this good
WINDOW_MIN = int(os.environ.get("ALERT_WINDOW_MIN", "30"))   # only inside the last N minutes
MIN_PRIZE = float(os.environ.get("ALERT_MIN_PRIZE", "20000"))
RE_ALERT_PP = float(os.environ.get("ALERT_RE_PP", "0.05"))   # re-ping only if this much better
SIMS = int(os.environ.get("ALERT_SIMS", "6000"))             # fewer than the backtest; live


def _prize(race) -> float:
    try:
        return float((race.get("prize") or "").replace("£", "").replace(",", "").strip())
    except ValueError:
        return 0.0


def is_major(race) -> bool:
    """Class 1-2, or a pattern race, or prize at/above the threshold. Any of the three."""
    return ((race.get("race_class") or "") in ("Class 1", "Class 2")
            or bool((race.get("pattern") or "").strip())
            or _prize(race) >= MIN_PRIZE)


def evaluate(race, now):
    """(secs_to_off, [qualifying picks]) or None if the race cannot be evaluated."""
    try:
        odt = datetime.fromisoformat(race["off_dt"])
    except Exception:
        return None
    secs = (odt - now).total_seconds()
    if not (0 < secs <= WINDOW_MIN * 60):
        return None
    if race.get("is_abandoned") or not is_major(race):
        return None

    runners = [r for r in race.get("runners") or []
               if str(r.get("jockey", "")).upper() != "NON-RUNNER"]
    if len(runners) < 5:
        return None
    # 🔴 CHANGED 23 Aug 2026. This used `exchange_price()`, which reads Betfair ALONE
    # (`fair_value.EXCHANGES = ("Betfair Exchange",)`). On 20-21 Aug a backtest showed that half
    # of a strategy's qualifying offers existed only because Betfair disagreed with Smarkets and
    # Matchbook, on illiquid longshots where a last traded price is one small bet at a silly
    # number. The alerter inherited exactly that fault, and it showed: alerts fired at +62%,
    # +68% and +117.4% EV between 19 and 22 Aug -- figures no real promotional edge produces.
    #
    # Fair value is now the median of EVERY source except the book being priced, which scored
    # best on log loss against 107 settled races AND is twenty times better calibrated in
    # backtest (predicted +11.9% vs realised +16.9%, against +13.3% vs +132.8% for the exchange
    # median). Normalisation moves proportional -> power for the same reason: it won at every
    # window for every source, 40 of 40 comparisons.
    #
    # ⚠ CORRECTED 23 Aug 2026 (second pass). An earlier version of this comment said each runner
    # is priced against the crowd EXCLUDING its own best book. It is not -- `exclude=None` below
    # means every source votes, the book being judged included. `backtest.py` DOES exclude it
    # (`all_source_price(q, a.book)`), so the live alerter is not running quite the estimator the
    # backtest validated. Excluding per book would need one Monte Carlo per book per race, and
    # with ~33 sources the median barely moves; the direction is conservative, because the
    # outlier being backed drags the median toward itself and LOWERS measured EV. Say this out
    # loud whenever a live number is quoted beside a backtest number.
    prices = [all_source_price({e.get("bookmaker"): e.get("decimal")
                                for e in (r.get("odds") or [])}, exclude=None)
              for r in runners]
    if any(p is None for p in prices):
        return None                     # incomplete book -- skip, never patch

    # ⚠ An all-source book carries bookmaker margin and sums to ~1.24, not the ~1.03 of an
    # exchange book. Judging it by the exchange ceiling rejects every race -- that happened once
    # and looked like a finding.
    if overround(prices) > MAX_OVERROUND_ALL:
        return None

    q = normalise_power(prices)
    topk = topk_probabilities(q, 10, n_sims=SIMS)
    picks = []
    for i, r in enumerate(runners):
        quotes = parse_quotes(r.get("odds"))
        if not quotes:
            continue
        best = None
        for qt in quotes:
            k = min(qt.places, len(topk[i]))
            ev = offer_ev(qt, q[i], topk[i][k - 1])
            if best is None or ev > best[1]:
                best = (qt, ev)
        qt, ev = best
        # A reading this large means the feed broke, not that the offer is good. This is a rail
        # against garbage, NOT a cap on value -- see fair_price_v2.ev_is_sane.
        if ev > SANITY_EV:
            continue
        if ev > MIN_EV:
            picks.append({"horse": r.get("horse"), "book": qt.bookmaker,
                          "dec": qt.decimal, "places": qt.places, "denom": qt.denom,
                          "ev": ev, "exch": prices[i]})
    if not picks:
        return None
    picks.sort(key=lambda p: -p["ev"])
    fires = len(picks) >= MIN_RUNNERS or picks[0]["ev"] >= SOLO_EV
    return (secs, picks) if fires else None


def compose(race, secs, picks) -> tuple[str, str]:
    head = (f"{race.get('off_time')} {race.get('course')} — "
            f"{len(picks)} over {MIN_EV:+.0%}")
    lines = [f"{race.get('race_name')}",
             f"{race.get('race_class') or race.get('pattern') or ''} · "
             f"{race.get('field_size')} runners · {race.get('prize')}",
             f"{secs/60:.0f} min to off", ""]
    for p in picks[:6]:
        lines.append(f"{p['ev']:+6.1%}  {p['horse'][:20]:<20} {p['book'][:12]:<12} "
                     f"{p['dec']}  {p['places']}pl@1/{int(p['denom'])}")
    lines += ["", "book complete · EV vs the median of every other source",
              "⚠ in-sample rule. Out of sample: 463 bets, no answer."]
    return head, "\n".join(lines)


# --- delivery ----------------------------------------------------------------
def _post(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status


def notify(title: str, body: str) -> list[str]:
    """Push to whichever channels are configured. Returns the ones that worked."""
    ok = []
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        try:
            _post(f"https://ntfy.sh/{urllib.parse.quote(topic)}",
                  body.encode("utf-8"),
                  {"Title": title.encode("utf-8"), "Priority": "high", "Tags": "horse"})
            ok.append("ntfy")
        except Exception:
            pass
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if tok and chat:
        try:
            payload = urllib.parse.urlencode(
                {"chat_id": chat, "text": f"*{title}*\n```\n{body}\n```",
                 "parse_mode": "Markdown"}).encode()
            _post(f"https://api.telegram.org/bot{tok}/sendMessage", payload,
                  {"Content-Type": "application/x-www-form-urlencoded"})
            ok.append("telegram")
        except Exception:
            pass
    if os.environ.get("ALERT_DESKTOP", "1") == "1":
        try:                                    # Windows toast, no dependency
            import subprocess
            ps = (f'[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications,'
                  f' ContentType = WindowsRuntime] > $null; '
                  f'$t = [Windows.UI.Notifications.ToastNotificationManager]::'
                  f'GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02); '
                  f'$t.GetElementsByTagName("text")[0].AppendChild($t.CreateTextNode('
                  f'"{title}")) > $null; '
                  f'$t.GetElementsByTagName("text")[1].AppendChild($t.CreateTextNode('
                  f'"{body.splitlines()[0] if body else ""}")) > $null; '
                  f'[Windows.UI.Notifications.ToastNotificationManager]::'
                  f'CreateToastNotifier("EV Recorder").Show('
                  f'[Windows.UI.Notifications.ToastNotification]::new($t))')
            subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, timeout=15)
            ok.append("desktop")
        except Exception:
            pass
    return ok


def _load_sent() -> dict:
    try:
        return json.loads(SENT.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_sent(d: dict) -> None:
    try:
        SENT.parent.mkdir(parents=True, exist_ok=True)
        tmp = SENT.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        tmp.replace(SENT)
    except Exception:
        pass


def check(cards, now=None, dry=False) -> list[str]:
    """Called by the recorder after every poll. Never raises. Returns lines for the log."""
    out = []
    try:
        now = now or datetime.now(timezone.utc)
        sent = _load_sent()
        for race in cards:
            res = evaluate(race, now)
            if not res:
                continue
            secs, picks = res
            rid = race.get("race_id")
            best = picks[0]["ev"]
            prev = sent.get(rid)
            # De-duplicate: one ping per race, and only again if materially better.
            if prev is not None and best < prev + RE_ALERT_PP:
                continue
            title, body = compose(race, secs, picks)
            if dry:
                out.append(f"WOULD ALERT: {title}\n{body}\n")
            else:
                ch = notify(title, body)
                out.append(f"ALERT [{','.join(ch) or 'NO CHANNEL CONFIGURED'}] {title}")
            sent[rid] = best
        if not dry:
            _save_sent(sent)
    except Exception as exc:                    # never propagate into the recorder
        out.append(f"⚠ alerting failed ({type(exc).__name__}: {exc}) -- recording unaffected")
    return out


def main() -> None:
    import argparse
    import gzip
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="send one test notification")
    ap.add_argument("--replay", metavar="YYYY-MM-DD",
                    help="what WOULD have fired that day, from the stored raw payloads")
    a = ap.parse_args()

    if a.test:
        ch = notify("🐎 test alert", "If you can read this, alerting works.\nEV recorder.")
        print(f"  delivered via: {', '.join(ch) if ch else 'NOTHING — no channel configured'}")
        if not ch:
            print("  Set NTFY_TOPIC (easiest) or TELEGRAM_TOKEN + TELEGRAM_CHAT_ID in .env")
        return

    if a.replay:
        d = ROOT / "data" / "live" / "odds_recorder" / "raw" / a.replay
        files = sorted(d.glob("*.json.gz"))
        if not files:
            sys.exit(f"no raw payloads in {d}")
        print(f"  replaying {len(files)} polls from {a.replay}\n")
        fired = 0
        for fp in files:
            with gzip.open(fp, "rt", encoding="utf-8") as fh:
                blob = json.load(fh)
            now = datetime.fromisoformat(blob["observed_at"])
            for line in check(blob.get("racecards") or [], now=now, dry=True):
                print(line)
                fired += 1
        print(f"\n  {fired} alerts would have fired on {a.replay}.")
        print("  ⚠ Replay reuses one alerts_sent.json across the day, so de-duplication")
        print("     behaves as it would live.")
        return
    print("nothing to do; try --test or --replay YYYY-MM-DD")


if __name__ == "__main__":
    main()
