"""The recorder must be able to load the alerter, and the alerter must respect its own bar.

The recorder swallows an import failure on purpose, so that alerting can never stop a recording.
The cost is that a broken import is silent. These tests make it visible.

The prices below are made up. Nothing here is market data, and nothing is sent or saved.
"""
import runpy
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_alerter(monkeypatch, tmp_path):
    """The `live_value` module exactly as the recorder script sees it."""
    recorder = runpy.run_path(str(ROOT / "data_pull" / "record_odds.py"), run_name="under_test")
    alerter = recorder["live_value"]
    assert alerter is not None, recorder["ALERT_IMPORT_ERROR"]
    # Fix the thresholds so a local .env cannot change the result, and keep state out of data/.
    for name, value in {"MIN_EV": 0.10, "MIN_RUNNERS": 2, "SOLO_EV": 0.20, "WINDOW_MIN": 30,
                        "MIN_PRIZE": 20000.0, "SENT": tmp_path / "alerts_sent.json"}.items():
        monkeypatch.setattr(alerter, name, value)
    return alerter


def made_up_race(now, race_class, prize):
    """Eight runners priced at 8.0 by ten books. One book is more generous on two of them."""
    runners = []
    for i in range(8):
        odds = [{"bookmaker": f"Book {n}", "decimal": "8.0", "ew_places": "3", "ew_denom": "5"}
                for n in range(10)]
        if i < 2:
            odds.append({"bookmaker": "Promo Book", "decimal": "9.0", "ew_places": "4",
                         "ew_denom": "5"})
        runners.append({"horse": f"Runner {i}", "odds": odds})
    return {"race_id": "made-up", "course": "Nowhere", "off_time": "3:00",
            "off_dt": (now + timedelta(minutes=15)).isoformat(), "race_name": "Made-up Handicap",
            "race_class": race_class, "prize": prize, "field_size": "8", "runners": runners}


def test_recorder_loads_the_alerter_and_a_major_race_fires(monkeypatch, tmp_path):
    alerter = load_alerter(monkeypatch, tmp_path)
    now = datetime(2026, 1, 1, 14, 45, tzinfo=timezone.utc)
    lines = alerter.check([made_up_race(now, "Class 2", "£38,000")], now=now, dry=True)
    assert len(lines) == 1
    assert lines[0].startswith("WOULD ALERT")


def test_ordinary_race_stays_quiet(monkeypatch, tmp_path):
    alerter = load_alerter(monkeypatch, tmp_path)
    now = datetime(2026, 1, 1, 14, 45, tzinfo=timezone.utc)
    assert alerter.check([made_up_race(now, "Class 5", "£4,000")], now=now, dry=True) == []
