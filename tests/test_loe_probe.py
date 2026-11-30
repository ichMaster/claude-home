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
