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


# --- t1367: midnight rollover is not news ---------------------------------------------------
# At 00:05 the probe starts serving tomorrow's windows as today's (t1291) and yesterday's
# entry leaves the signature — same facts, different string, and the watcher spoke every
# night the next day had windows. main() compares loe through loe_changed().

DAY16 = datetime.date(2026, 12, 16)


def at16(hm):
    h, m = (int(x) for x in hm.split(":"))
    return datetime.datetime.combine(DAY16, datetime.time(h, m)).timestamp()


def rec16(intervals, tomorrow=None):
    v = {"cherga": "4.1", "intervals": intervals, "updated": "станом на 22:10 15.12.2026",
         "schedule": ", ".join(f"{a}-{b}" for a, b in intervals),
         "day": DAY16.isoformat()}
    if tomorrow is not None:
        v["tomorrow"] = {"day": "2026-12-17", "intervals": tomorrow,
                         "schedule": ", ".join(f"{a}-{b}" for a, b in tomorrow)}
    return {"id": "loe", "severity": "warn", "value": v, "text": "Світло: …"}


TOM = [("08:00", "11:00")]


def test_midnight_rollover_is_not_news():
    """TC1 regression: the evening already said tomorrow's plan; 00:05 repeats nothing."""
    evening = watch.signature(rec(ONE, tomorrow=TOM), at("23:35"))
    after_midnight = watch.signature(rec16(TOM), at16("00:05"))
    assert not watch.loe_changed(evening, after_midnight)


def test_a_new_tomorrow_after_rollover_is_news():
    """TC2: the operator publishing the 17th is the half he acts on in the evening."""
    morning = watch.signature(rec16(TOM), at16("00:05"))
    evening = watch.signature(rec16(TOM, tomorrow=[("13:00", "15:00")]), at16("20:05"))
    assert watch.loe_changed(morning, evening)


def test_a_withdrawn_today_schedule_is_news():
    """TC3: outages cancelled mid-day — the ✅ recovery path must still see a change."""
    with_windows = watch.signature(rec(ONE), at("09:00"))
    cancelled = watch.signature(rec([]), at("10:00"))
    assert watch.loe_changed(with_windows, cancelled)


def test_an_old_flat_signature_reads_as_changed():
    """TC4 edge: the pre-t1367 stored format compares the old way, once, then converts."""
    assert watch.loe_changed("12:00-16:00||", watch.signature(rec(ONE), at("09:00")))


def test_an_unchanged_day_is_not_news_via_loe_changed():
    """The plain path: same record, same tick shape — silent."""
    a = watch.signature(rec(ONE), at("09:00"))
    b = watch.signature(rec(ONE), at("09:15"))
    assert not watch.loe_changed(a, b)


def test_a_day_without_outages_is_stable():
    """TC5 edge: nothing scheduled, and nothing to repeat about it."""
    assert (watch.signature(rec([]), at("09:00"))
            == watch.signature(rec([], "станом на 10:00 15.12.2026"), at("16:00")))


def test_unparsable_times_do_not_raise():
    """TC5 edge: a malformed interval must not take the whole run down."""
    bad = {"id": "loe", "severity": "warn", "text": "x",
           "value": {"intervals": [("щось", "інше"), None, ("12:00",)]}}
    assert isinstance(watch.signature(bad, at("09:00")), str)


# --- t1372: an API failure is said once; recovery to the same schedule is silent ------------
# A failed fetch emits {ok: false, severity: warn} with no value. The t1367 signature read
# that as an empty day — the «Графік недоступний» warn never fired, and the API coming back
# re-announced the unchanged schedule.

def fail_rec(text="Графік недоступний: HTTP 500"):
    return {"id": "loe", "ok": False, "severity": "warn", "text": text}


def test_an_api_failure_is_news_once():
    """t1372 TC1 regression: the unavailability warn must go out."""
    good = watch.signature(rec(ONE), at("09:00"))
    fail = watch.signature(fail_rec(), at("09:15"), prev_sig=good)
    assert watch.loe_changed(good, fail)


def test_a_lasting_api_failure_is_not_news():
    """t1372 TC2: said once, like a lasting outage of the electricity itself."""
    good = watch.signature(rec(ONE), at("09:00"))
    fail1 = watch.signature(fail_rec(), at("09:15"), prev_sig=good)
    fail2 = watch.signature(fail_rec(), at("09:30"), prev_sig=fail1)
    assert not watch.loe_changed(fail1, fail2)


def test_recovery_to_an_unchanged_schedule_is_silent():
    """t1372 TC3 regression: the schedule was announced before the API died."""
    good = watch.signature(rec(ONE), at("09:00"))
    fail = watch.signature(fail_rec(), at("09:15"), prev_sig=good)
    back = watch.signature(rec(ONE), at("09:30"))
    assert not watch.loe_changed(fail, back)


def test_recovery_to_a_changed_schedule_is_news():
    """t1372 TC4: a change must not be swallowed by the API outage."""
    good = watch.signature(rec(ONE), at("09:00"))
    fail = watch.signature(fail_rec(), at("09:15"), prev_sig=good)
    back = watch.signature(rec([("12:30", "16:00")]), at("09:30"))
    assert watch.loe_changed(fail, back)


def test_a_different_error_text_is_not_news():
    """t1372 TC5 edge: 500 turning into a timeout is the same unavailability."""
    good = watch.signature(rec(ONE), at("09:00"))
    fail1 = watch.signature(fail_rec("Графік недоступний: HTTP 500"), at("09:15"),
                            prev_sig=good)
    fail2 = watch.signature(fail_rec("Графік недоступний: мережа"), at("09:30"),
                            prev_sig=fail1)
    assert not watch.loe_changed(fail1, fail2)


def test_a_failure_on_the_first_run_is_news():
    """t1372 TC6 edge: nothing stored yet — the warn still goes out."""
    fail = watch.signature(fail_rec(), at("09:15"), prev_sig=None)
    assert watch.loe_changed(None, fail)


# --- t1373: tomorrow's withdrawn outage is news ---------------------------------------------

def test_a_withdrawn_tomorrow_is_news():
    """t1373 TC1 regression: he plans the evening around a cancelled outage otherwise."""
    announced = watch.signature(rec(ONE, tomorrow=TOM), at("20:00"))
    withdrawn = watch.signature(rec(ONE, tomorrow=[]), at("20:15"))
    assert watch.loe_changed(announced, withdrawn)
