"""t1175 — a moved occurrence of a recurring event must not be listed twice.

Google's ICS carries the master VEVENT (RRULE intact) plus an override VEVENT with
RECURRENCE-ID and the new DTSTART; ignoring RECURRENCE-ID expanded the master to the old
time *and* listed the override — a phantom slot beside the real one.
"""
import importlib.util
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cal_probe", ROOT / "status" / "probes" / "cal.py")
cal = importlib.util.module_from_spec(spec)
sys.modules["cal_probe"] = cal
spec.loader.exec_module(cal)

TZ = ZoneInfo("Europe/Kyiv")

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:ev1@test
DTSTART;TZID=Europe/Kyiv:20261112T100000
DTEND;TZID=Europe/Kyiv:20261112T110000
RRULE:FREQ=WEEKLY
SUMMARY:Зустріч
END:VEVENT
BEGIN:VEVENT
UID:ev1@test
RECURRENCE-ID;TZID=Europe/Kyiv:20261119T100000
DTSTART;TZID=Europe/Kyiv:20261119T150000
DTEND;TZID=Europe/Kyiv:20261119T160000
SUMMARY:Зустріч
END:VEVENT
END:VCALENDAR
"""


def window(day):
    lo = datetime(2026, 11, day, 0, 0, tzinfo=TZ)
    hi = datetime(2026, 11, day, 23, 59, tzinfo=TZ)
    return lo, hi


def test_a_moved_occurrence_is_listed_once_at_the_new_time():
    """TC1: the week of the move shows 15:00 only — 10:00 no longer exists."""
    got = cal.events(ICS, *window(19))
    assert [e["start"].hour for e in got] == [15]


def test_an_untouched_week_keeps_the_original_time():
    """TC2: the master still expands where nothing was moved."""
    got = cal.events(ICS, *window(26))
    assert [e["start"].hour for e in got] == [10]


def test_exdate_still_drops_a_cancelled_occurrence():
    """TC3: deletions keep working beside moves."""
    ics = ICS.replace("RRULE:FREQ=WEEKLY",
                      "RRULE:FREQ=WEEKLY\nEXDATE;TZID=Europe/Kyiv:20261126T100000")
    assert cal.events(ics, *window(26)) == []


# --- t1180: VALUE=DATE-TIME is not VALUE=DATE -------------------------------------------------

def test_an_explicit_datetime_value_is_a_timed_event():
    """TC1 (t1180): a valid non-Google feed writes the default type out loud; one such
    event used to raise in the all-day branch and mark the whole calendar «не прочитано»."""
    ics = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:dt1@test
DTSTART;VALUE=DATE-TIME;TZID=Europe/Kyiv:20261118T100000
DTEND;VALUE=DATE-TIME;TZID=Europe/Kyiv:20261118T110000
SUMMARY:Нарада
END:VEVENT
END:VCALENDAR
"""
    got = cal.events(ics, *window(18))
    assert [(e["start"].hour, e["allday"]) for e in got] == [(10, False)]


def test_a_real_allday_event_still_reads_as_allday():
    """TC2 (t1180): the token fix must not lose the genuine all-day form."""
    ics = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:ad1@test
DTSTART;VALUE=DATE:20261118
DTEND;VALUE=DATE:20261119
SUMMARY:День без годин
END:VEVENT
END:VCALENDAR
"""
    got = cal.events(ics, *window(18))
    assert [e["allday"] for e in got] == [True]


# --- t1181: a date-form or naive UNTIL must not collapse the recurrence -----------------------

ALLDAY_UNTIL = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:au1@test
DTSTART;VALUE=DATE:20261101
DTEND;VALUE=DATE:20261102
RRULE:FREQ=WEEKLY;UNTIL=20261122
SUMMARY:Щотижневе без годин
END:VEVENT
END:VCALENDAR
"""


def test_a_recurring_allday_event_with_until_is_listed():
    """TC1 (t1181): Google's own export shape — date DTSTART, date UNTIL — used to make
    rrulestr raise and the whole series silently vanish into the first occurrence."""
    got = cal.events(ALLDAY_UNTIL, *window(15))     # 2026-11-15 is a Sunday occurrence
    assert [e["summary"] for e in got] == ["Щотижневе без годин"]


def test_the_until_bound_still_holds():
    """TC2 (t1181): the normalised UNTIL still ends the series where he ended it."""
    assert cal.events(ALLDAY_UNTIL, *window(29)) == []


def test_a_naive_datetime_until_expands_too():
    """TC3 (t1181): a feed that forgets the Z suffix is read as local time, not dropped."""
    ics = ICS.replace("RRULE:FREQ=WEEKLY", "RRULE:FREQ=WEEKLY;UNTIL=20261231T000000")
    got = cal.events(ics, *window(26))
    assert [e["start"].hour for e in got] == [10]


# --- t1182: every EXDATE line counts, not only the first --------------------------------------

def test_two_exdate_lines_both_exclude():
    """TC1 (t1182): Google writes one EXDATE line per deleted occurrence; the second
    deleted week used to come back from the dead."""
    ics = ICS.replace("RRULE:FREQ=WEEKLY",
                      "RRULE:FREQ=WEEKLY\n"
                      "EXDATE;TZID=Europe/Kyiv:20261126T100000\n"
                      "EXDATE;TZID=Europe/Kyiv:20261203T100000")
    assert cal.events(ics, *window(26)) == []
    dec3 = (datetime(2026, 12, 3, 0, 0, tzinfo=TZ), datetime(2026, 12, 3, 23, 59, tzinfo=TZ))
    assert cal.events(ics, *dec3) == []


def test_a_comma_separated_exdate_still_works():
    """TC2 (t1182): the single-line, multi-date form must not regress."""
    ics = ICS.replace("RRULE:FREQ=WEEKLY",
                      "RRULE:FREQ=WEEKLY\n"
                      "EXDATE;TZID=Europe/Kyiv:20261126T100000,20261203T100000")
    assert cal.events(ics, *window(26)) == []


# --- t1270: a foreign-TZID recurrence is expanded in its own zone, not Kyiv wall time -----

NY_ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:ny1@test
DTSTART;TZID=America/New_York:20260902T090000
DTEND;TZID=America/New_York:20260902T100000
RRULE:FREQ=WEEKLY
SUMMARY:Дзвінок
END:VEVENT
END:VCALENDAR
"""


def test_ny_weekly_lands_at_the_true_kyiv_time_in_the_mismatch_week():
    """t1270 TC1 — 2026-10-28: the EU has switched (Oct 25), the US has not (Nov 1),
    so 09:00 New York is 15:00 Kyiv — not the 16:00 the Kyiv-wall expansion gave."""
    lo = datetime(2026, 10, 28, 0, 0, tzinfo=TZ)
    hi = datetime(2026, 10, 28, 23, 59, tzinfo=TZ)
    evs = cal.events(NY_ICS, lo, hi)
    assert len(evs) == 1
    assert evs[0]["start"].astimezone(TZ).strftime("%H:%M") == "15:00"


def test_ny_weekly_is_unchanged_outside_the_mismatch():
    """t1270 TC2 — 2026-11-11: both zones on winter time, 09:00 NY = 16:00 Kyiv."""
    lo = datetime(2026, 11, 11, 0, 0, tzinfo=TZ)
    hi = datetime(2026, 11, 11, 23, 59, tzinfo=TZ)
    evs = cal.events(NY_ICS, lo, hi)
    assert len(evs) == 1
    assert evs[0]["start"].astimezone(TZ).strftime("%H:%M") == "16:00"


# --- t1296: noos_blocks must honour the booked end, not assume one hour ---

import types


def _with_store(monkeypatch, events):
    """Serve noos_blocks a fake task store holding one open task with these events."""
    mod = types.ModuleType("store")
    mod.state = lambda: {"t1": {"status": "open", "title": "Акваріум", "events": events}}
    monkeypatch.setitem(sys.modules, "store", mod)


def test_an_allday_block_is_still_listed_in_the_afternoon(monkeypatch):
    """TC1: a date-only link spans its whole day, not 00:00-01:00."""
    _with_store(monkeypatch, [{"start": "2026-12-02", "end": "2026-12-03"}])
    lo = datetime(2026, 12, 2, 11, 0, tzinfo=TZ)
    hi = datetime(2026, 12, 3, 23, 59, tzinfo=TZ)
    assert [e["summary"] for e in cal.noos_blocks(lo, hi)] == ["Акваріум"]


def test_an_ongoing_timed_block_is_listed_past_its_first_hour(monkeypatch):
    """TC2: a 10:00-13:00 block queried at 11:30 is still running."""
    _with_store(monkeypatch, [{"start": "2026-12-02T10:00:00+02:00",
                               "end": "2026-12-02T13:00:00+02:00"}])
    lo = datetime(2026, 12, 2, 11, 30, tzinfo=TZ)
    hi = datetime(2026, 12, 3, 23, 59, tzinfo=TZ)
    assert len(cal.noos_blocks(lo, hi)) == 1


def test_a_link_without_an_end_keeps_the_hour_window(monkeypatch):
    """TC3: missing end falls back to the old one-hour window for a timed block."""
    _with_store(monkeypatch, [{"start": "2026-12-02T10:00:00+02:00"}])
    hi = datetime(2026, 12, 3, 23, 59, tzinfo=TZ)
    assert len(cal.noos_blocks(datetime(2026, 12, 2, 10, 30, tzinfo=TZ), hi)) == 1
    assert cal.noos_blocks(datetime(2026, 12, 2, 11, 30, tzinfo=TZ), hi) == []


def test_a_finished_block_is_not_listed(monkeypatch):
    """TC4: honouring the end must not resurrect the past."""
    _with_store(monkeypatch, [{"start": "2026-12-02T08:00:00+02:00",
                               "end": "2026-12-02T09:00:00+02:00"}])
    lo = datetime(2026, 12, 2, 11, 30, tzinfo=TZ)
    hi = datetime(2026, 12, 3, 23, 59, tzinfo=TZ)
    assert cal.noos_blocks(lo, hi) == []


# --- t1299: an all-day VEVENT without DTEND lasts a day, not an hour ---

NO_DTEND_ALLDAY_ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:allday-nodtend@test
DTSTART;VALUE=DATE:20261203
SUMMARY:День народження
END:VEVENT
END:VCALENDAR
"""

NO_DTEND_TIMED_ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:timed-nodtend@test
DTSTART;TZID=Europe/Kyiv:20261203T100000
SUMMARY:Дзвінок
END:VEVENT
END:VCALENDAR
"""


def test_a_dtend_less_allday_event_is_listed_in_the_afternoon():
    """TC1: RFC 5545 gives a VALUE=DATE event with no DTEND one full day."""
    lo = datetime(2026, 12, 3, 11, 0, tzinfo=TZ)
    hi = datetime(2026, 12, 4, 23, 59, tzinfo=TZ)
    evs = cal.events(NO_DTEND_ALLDAY_ICS, lo, hi)
    assert [e["summary"] for e in evs] == ["День народження"]
    assert evs[0]["allday"] is True


def test_a_dtend_less_timed_event_keeps_the_hour_fallback():
    """TC2: a timed event with no DTEND still defaults to one hour."""
    hi = datetime(2026, 12, 4, 23, 59, tzinfo=TZ)
    assert len(cal.events(NO_DTEND_TIMED_ICS,
                          datetime(2026, 12, 3, 10, 30, tzinfo=TZ), hi)) == 1
    assert cal.events(NO_DTEND_TIMED_ICS,
                      datetime(2026, 12, 3, 11, 30, tzinfo=TZ), hi) == []


# --- t1300: an ongoing multi-day Noos block must not be labelled «завтра» ---

def test_day_word_for_an_ongoing_block_is_its_start_date():
    """TC1: started five days ago, still running — the label is the date."""
    from datetime import date
    today = date(2026, 12, 3)
    assert cal.day_word(date(2026, 11, 28), today) == "28.11"


def test_day_word_today_and_tomorrow_are_unchanged():
    """TC2: the two labels that were already right stay right."""
    from datetime import date
    today = date(2026, 12, 3)
    assert cal.day_word(date(2026, 12, 3), today) == "сьогодні"
    assert cal.day_word(date(2026, 12, 4), today) == "завтра"


# --- t1375: one unparsable event must not take the whole calendar down ----------------------

BAD_ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:bad1@test
DTSTART;TZID=Europe/Kyiv:20261112T090000
DTEND;TZID=Europe/Kyiv:garbage
SUMMARY:Зламана
END:VEVENT
BEGIN:VEVENT
UID:ok1@test
DTSTART;TZID=Europe/Kyiv:20261112T100000
DTEND;TZID=Europe/Kyiv:20261112T110000
SUMMARY:Жива
END:VEVENT
END:VCALENDAR
"""


def test_a_garbled_dtend_skips_only_that_event():
    """t1375 TC1 regression: the valid event survives its broken neighbour — the whole
    calendar used to read «не прочитано» (the t1180 crash class)."""
    got = cal.events(BAD_ICS, *window(12))
    assert [e["summary"] for e in got] == ["Жива"]


def test_a_garbled_dtstart_skips_only_that_event():
    """t1375 TC2: same for the start."""
    ics = BAD_ICS.replace("DTSTART;TZID=Europe/Kyiv:20261112T090000",
                          "DTSTART;TZID=Europe/Kyiv:пусто").replace(
                          "DTEND;TZID=Europe/Kyiv:garbage",
                          "DTEND;TZID=Europe/Kyiv:20261112T093000")
    got = cal.events(ics, *window(12))
    assert [e["summary"] for e in got] == ["Жива"]


def test_the_surviving_event_keeps_its_time():
    """t1375 TC3 edge: no parsing state leaks from the broken event into the next."""
    got = cal.events(BAD_ICS, *window(12))
    assert [e["start"].hour for e in got] == [10]
