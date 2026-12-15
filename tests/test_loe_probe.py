"""t1289: the outage schedule comes from the operator's own API.

The aggregator the probe used to scrape went silent on 2026-11-30, so the source is now
`api.loe.lviv.ua/api/menus?type=photo-grafic`. Parsing is a pure function, so a day is
tested from a stored response with no network.
"""
import datetime
import importlib
import json
from pathlib import Path

import pytest

loe = importlib.import_module("status.probes.loe")

DATA = Path(__file__).parent / "data" / "loe-menus.json"


def payload():
    return json.loads(DATA.read_text(encoding="utf-8"))


def at(hm, day="2026-11-30"):
    return datetime.datetime.fromisoformat(f"{day}T{hm}")


def set_line(doc, group_line, *, name="Today", heading="30.11.2026"):
    """Replace the schedule body of one menu item, keeping the real shape."""
    items = doc["hydra:member"][0]["menuItems"]
    for it in items:
        if it.get("name") == name:
            it["rawHtml"] = (
                f"<div><p><b>Графік погодинних відключень на {heading}</b></p>\n"
                "<p><b>Інформація станом на 19:43 29.11.2026</b></p>\n"
                f"<p>{group_line}</p>\n</div>"
            )
            return doc
    raise AssertionError(f"no {name} item in the sample")


# --- TC1 regression -----------------------------------------------------------------

def test_the_queue_line_of_the_real_response_is_read():
    r = loe.schedule(payload(), "4.1", at("08:43"))
    assert r["ok"] is True
    assert r["value"]["intervals"] == [("19:00", "21:00")]
    assert "19:00" in r["value"]["schedule"] and "21:00" in r["value"]["schedule"]
    assert r["value"]["cherga"] == "4.1"


def test_another_queue_reads_its_own_line():
    r = loe.schedule(payload(), "1.2", at("08:43"))
    assert r["value"]["intervals"] == [("08:00", "12:00")]


# --- TC2 a schedule for another day is not today's ----------------------------------

def test_a_schedule_dated_yesterday_is_not_served_as_today():
    doc = set_line(payload(), "Група 4.1. Електроенергії немає з 19:00 до 21:00.",
                   heading="29.11.2026")
    r = loe.schedule(doc, "4.1", at("08:43"))
    assert r["ok"] is True
    assert r["value"]["intervals"] == []
    assert "29" in r["text"]
    assert "інш" in r["text"].lower() or "не на сьогодні" in r["text"].lower()


# --- TC3 the queue is absent from the schedule --------------------------------------

def test_a_queue_absent_from_the_schedule_is_not_an_error():
    doc = set_line(payload(), "Група 1.1. Електроенергії немає з 15:30 до 19:00.")
    r = loe.schedule(doc, "4.1", at("08:43"))
    assert r["ok"] is True
    assert r["value"]["intervals"] == []
    assert "не заплановано" in r["text"]
    assert r["severity"] == "info"


# --- TC4 several windows in one line ------------------------------------------------

def test_two_windows_in_one_line_are_both_read():
    doc = set_line(payload(),
                   "Група 4.1. Електроенергії немає з 08:00 до 12:00 та з 15:30 до 19:00.")
    r = loe.schedule(doc, "4.1", at("07:00"))
    assert r["value"]["intervals"] == [("08:00", "12:00"), ("15:30", "19:00")]


# --- TC5 tomorrow -------------------------------------------------------------------

def test_an_empty_tomorrow_claims_nothing():
    r = loe.schedule(payload(), "4.1", at("08:43"))
    assert not r["value"].get("tomorrow")


def test_a_published_tomorrow_is_reported_separately():
    doc = set_line(payload(), "Група 4.1. Електроенергії немає з 06:00 до 09:00.",
                   name="Tomorrow", heading="01.12.2026")
    r = loe.schedule(doc, "4.1", at("08:43"))
    assert r["value"]["intervals"] == [("19:00", "21:00")]
    assert r["value"]["tomorrow"]["intervals"] == [("06:00", "09:00")]


# --- TC6 the relative state ---------------------------------------------------------

@pytest.mark.parametrize("clock, expected", [
    ("08:43", "вимкнуть о 19:00"),
    ("19:30", "зараз без світла"),
    ("22:00", "вже минули"),
])
def test_the_text_is_relative_to_the_moment(clock, expected):
    r = loe.schedule(payload(), "4.1", at(clock))
    assert expected in r["text"]


# --- t1290: an empty Today body is "unavailable", never "no outages" -----------------

def blank_today(doc, *, drop_key=False):
    for it in doc["hydra:member"][0]["menuItems"]:
        if it.get("name") == "Today":
            if drop_key:
                it.pop("rawHtml", None)
            else:
                it["rawHtml"] = ""
            return doc
    raise AssertionError("no Today item in the sample")


@pytest.mark.parametrize("drop_key", [False, True])
def test_an_empty_today_body_is_unavailable_not_all_clear(drop_key):
    r = loe.schedule(blank_today(payload(), drop_key=drop_key), "4.1", at("08:43"))
    assert r["ok"] is False
    assert r["severity"] == "warn"
    assert "недоступ" in r["text"].lower()
    assert "не заплановано" not in r["text"]
    assert r["ttl"] == 300


# --- t1291: the current day sitting under the Tomorrow item is served ----------------

def test_the_current_day_under_tomorrow_is_served_after_midnight():
    doc = set_line(payload(), "Група 4.1. Електроенергії немає з 19:00 до 21:00.",
                   heading="29.11.2026")
    doc = set_line(doc, "Група 4.1. Електроенергії немає з 00:00 до 04:00.",
                   name="Tomorrow", heading="30.11.2026")
    r = loe.schedule(doc, "4.1", at("00:30"))
    assert r["value"]["intervals"] == [("00:00", "04:00")]
    assert r["value"]["day"] == "2026-11-30"
    assert r["severity"] == "warn"
    assert "зараз без світла" in r["text"]
    assert not r["value"].get("tomorrow")


def test_a_tomorrow_dated_elsewhere_does_not_rescue_a_stale_today():
    doc = set_line(payload(), "Група 4.1. Електроенергії немає з 19:00 до 21:00.",
                   heading="28.11.2026")
    doc = set_line(doc, "Група 4.1. Електроенергії немає з 00:00 до 04:00.",
                   name="Tomorrow", heading="29.11.2026")
    r = loe.schedule(doc, "4.1", at("08:43"))
    assert r["value"]["intervals"] == []
    assert "інш" in r["text"].lower()


# --- TC7 a dead source --------------------------------------------------------------

def test_a_transport_error_is_reported_as_a_warning(monkeypatch):
    def boom(url, timeout=0):
        raise OSError("Remote end closed connection without response")
    monkeypatch.setattr(loe, "fetch", boom)
    r = loe.run("4.1", at("08:43"))
    assert r["ok"] is False
    assert r["severity"] == "warn"
    assert "Remote end closed" in r["text"]


def test_a_payload_without_the_schedule_item_is_reported_not_crashed():
    r = loe.schedule({"hydra:member": []}, "4.1", at("08:43"))
    assert r["ok"] is False
    assert r["severity"] == "warn"


# --- t1358 both envelopes of the same menus -----------------------------------------

def as_array(doc):
    """The same menus as the operator serves them without `jsonld=1`: a bare JSON array."""
    return doc["hydra:member"]


def test_the_bare_array_envelope_is_read_like_the_hydra_one():
    """TC1: the array form used to raise `'list' object has no attribute 'get'`."""
    assert loe.item(as_array(payload()), "Today") is not None


def test_both_envelopes_give_the_same_record():
    """TC2: the envelope is packaging — the day must come out identical."""
    hydra = loe.schedule(payload(), "4.1", at("08:43"))
    array = loe.schedule(as_array(payload()), "4.1", at("08:43"))
    assert array == hydra


@pytest.mark.parametrize("junk", ["", "schedule", 7, None, [1, 2], [{"menuItems": "x"}]])
def test_a_payload_of_the_wrong_shape_is_reported_not_crashed(junk):
    """TC3: anything unreadable is the existing warning, never an exception."""
    r = loe.schedule(junk, "4.1", at("08:43"))
    assert r["ok"] is False
    assert r["severity"] == "warn"
