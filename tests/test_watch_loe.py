"""t1359 — one notice per outage.

The watcher used to re-announce the same outage on every republish of the operator's
«станом на …» stamp: 82 messages in 8 days, almost all of them one window with a different
countdown. The signature now reads the windows and a 15-minute heads-up, nothing else.
"""
import datetime
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "status"))

watch = importlib.import_module("watch")

DAY = datetime.date(2026, 12, 15)


def at(hm):
    h, m = (int(x) for x in hm.split(":"))
    return datetime.datetime.combine(DAY, datetime.time(h, m)).timestamp()


def rec(intervals, updated="станом на 19:43 14.12.2026", tomorrow=None):
    v = {"cherga": "4.1", "intervals": intervals, "updated": updated,
         "schedule": ", ".join(f"{a}-{b}" for a, b in intervals),
         "day": DAY.isoformat()}
    if tomorrow is not None:
        v["tomorrow"] = {"day": "2026-12-16", "intervals": tomorrow,
                         "schedule": ", ".join(f"{a}-{b}" for a, b in tomorrow)}
    return {"id": "loe", "severity": "warn", "value": v,
            "text": "Світло: вимкнуть о 12:00 (через 11 год 41 хв), до 16:00"}


ONE = [("12:00", "16:00")]


def test_a_republished_identical_schedule_is_not_news():
    """TC1 regression: only the operator's stamp moved, the day did not."""
    a = watch.signature(rec(ONE, "станом на 19:43 14.12.2026"), at("00:19"))
    b = watch.signature(rec(ONE, "станом на 07:05 15.12.2026"), at("00:34"))
    assert a == b


def test_a_changed_window_is_news():
    """TC2: a different schedule must still speak."""
    assert (watch.signature(rec(ONE), at("00:19"))
            != watch.signature(rec([("12:30", "16:00")]), at("00:19")))


def test_a_changed_tomorrow_is_news():
    """TC3: tomorrow's plan is the half he acts on in the evening."""
    assert (watch.signature(rec(ONE, tomorrow=[]), at("20:00"))
            != watch.signature(rec(ONE, tomorrow=[("08:00", "11:00")]), at("20:00")))


def test_the_heads_up_fires_once_inside_the_lead():
    """TC4: a quarter of an hour before the outage, and not again on the next tick."""
    far = watch.signature(rec(ONE), at("11:30"))
    near = watch.signature(rec(ONE), at("11:50"))
    nearer = watch.signature(rec(ONE), at("11:58"))
    assert far != near                 # the heads-up is a change → it is sent
    assert near == nearer              # the next tick inside the lead says nothing


def test_the_start_and_the_end_of_an_outage_are_silent():
    """t1366 regression: the watcher compares each tick to the PREVIOUS stored signature, and
    the last stored one is the lead-window's (the heads-up). The marker used to clear at the
    window start, so the first in-window tick was a change and the outage was announced a
    second time. Inside the window and after it, the signature must equal the 11:50 one."""
    heads_up = watch.signature(rec(ONE), at("11:50"))
    assert watch.signature(rec(ONE), at("12:05")) == heads_up
    assert watch.signature(rec(ONE), at("13:00")) == heads_up
    assert watch.signature(rec(ONE), at("17:00")) == heads_up


def test_a_second_window_gets_its_own_heads_up():
    """t1366 TC3: the sticky marker still moves for the next window — once."""
    two = [("12:00", "16:00"), ("18:00", "20:00")]
    after_first = watch.signature(rec(two), at("17:00"))
    lead_second = watch.signature(rec(two), at("17:50"))
    assert after_first != lead_second
    assert watch.signature(rec(two), at("18:05")) == lead_second


def test_a_day_without_outages_is_stable():
    """TC5 edge: nothing scheduled, and nothing to repeat about it."""
    assert (watch.signature(rec([]), at("09:00"))
            == watch.signature(rec([], "станом на 10:00 15.12.2026"), at("16:00")))


def test_unparsable_times_do_not_raise():
    """TC5 edge: a malformed interval must not take the whole run down."""
    bad = {"id": "loe", "severity": "warn", "text": "x",
           "value": {"intervals": [("щось", "інше"), None, ("12:00",)]}}
    assert isinstance(watch.signature(bad, at("09:00")), str)
