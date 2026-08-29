"""Shared rate limiting. Deliberately slower than the documented ceiling.

WHY THIS IS ITS OWN MODULE
--------------------------
The Racing API publishes a per-endpoint limit (2 req/s on `/v1/racecards/pro`, 5 req/s on
most others). Those are ceilings, not targets, and the cost asymmetry here is severe:

  * Finishing a 1,300-date pull in 25 minutes instead of 40 is worth nothing.
  * Getting throttled, rate-limited or flagged partway through a ONE-MONTH subscription
    window is worth a great deal, because the window does not come back.

So every script runs at **half the documented rate**, and — the part that was missing — a 429
does not just pause. A 429 means the current rate is wrong, so the limiter **slows down
permanently for the rest of the run** rather than pausing and charging back in at the same
speed. Rate is never restored automatically; if the run finishes slower, that is the correct
outcome.

Three further guards:

  * `Retry-After` is honoured when the server sends it, in preference to our own backoff.
  * Repeated 429s abort the run rather than continuing to knock. Eight is generous.
  * A hard floor stops a pathological backoff loop from sleeping for hours.

⚠ These limits are PER PROCESS. Running two scripts at once doubles the request rate against
the same account. Run them one at a time.
"""
from __future__ import annotations

import sys
import time

# ⚠ REVISED 6 Aug 2026 after a real 429 on a twelve-call probe that was already running at
# 0.5 req/s against a documented ceiling of 2 req/s. The published limit is not the binding one.
# So the safety fraction is now 0.15 rather than 0.5: on /v1/racecards/pro that is one request
# every 3.3 seconds. The full pull takes a couple of hours instead of 35 minutes, which is a
# trade worth making inside a one-month window that does not come back.
SAFETY = 0.15
# Never go slower than one request every 20s -- past that something is wrong, stop instead.
MAX_INTERVAL = 20.0


class AdaptiveLimiter:
    """Paces requests, and permanently slows down when the server pushes back."""

    def __init__(self, documented_rps: float, safety: float = SAFETY,
                 max_429: int = 8, label: str = "") -> None:
        self.interval = 1.0 / (documented_rps * safety)
        self.base_interval = self.interval
        self.max_429 = max_429
        self.label = label
        self.count_429 = 0
        self._last = 0.0

    def wait(self) -> None:
        gap = self.interval - (time.monotonic() - self._last)
        if gap > 0:
            time.sleep(gap)
        self._last = time.monotonic()

    def penalise(self, retry_after: str | None = None) -> None:
        """Called on a 429. Sleeps, then halves our rate for the REST OF THE RUN."""
        self.count_429 += 1
        if self.count_429 > self.max_429:
            sys.exit(
                f"\n{self.count_429} rate-limit responses{f' on {self.label}' if self.label else ''}. "
                f"Stopping rather than continuing to knock.\n"
                f"Nothing is lost -- the pullers are resumable. Wait an hour, then re-run; "
                f"consider --rate to go slower still, and check no other script is running."
            )

        try:
            pause = float(retry_after) if retry_after else 0.0
        except (TypeError, ValueError):
            pause = 0.0
        # Longer floor than before: the observed limit is stricter than documented, so a short
        # pause risks tripping again immediately and burning another strike.
        pause = pause or min(300.0, 30.0 * 2 ** (self.count_429 - 1))

        self.interval = min(MAX_INTERVAL, self.interval * 2)
        print(f"  ! 429 rate limited ({self.count_429}/{self.max_429}). Sleeping {pause:.0f}s, "
              f"then continuing at {1 / self.interval:.2f} req/s "
              f"(was {1 / self.base_interval:.2f}).", file=sys.stderr, flush=True)
        time.sleep(pause)

    def describe(self) -> str:
        return f"{1 / self.interval:.2f} req/s"


def polite_get(session, url, params, limiter: AdaptiveLimiter, timeout: int = 90):
    """GET with pacing and 429 handling. Returns the response, or None to retry the call.

    Returning None rather than looping internally keeps the caller in charge of what a retry
    means -- for a paginated fetch, re-issuing the same page is correct; for something else it
    might not be.
    """
    limiter.wait()
    resp = session.get(url, params=params, timeout=timeout)

    if resp.status_code == 429:
        limiter.penalise(resp.headers.get("Retry-After"))
        return None
    if resp.status_code == 401:
        sys.exit(
            "401 Unauthorized.\n"
            "  - Check the subscription is active and on the Pro plan.\n"
            "  - Use the API username/password from the dashboard, not the website login.\n"
            "  - /v1/racecards/pro and /v1/odds are Pro-only; Standard returns 401 on them."
        )
    if resp.status_code == 403:
        sys.exit("403 Forbidden -- the account may have been restricted. Stop and contact "
                 "support@theracingapi.com before retrying.")
    resp.raise_for_status()
    return resp
