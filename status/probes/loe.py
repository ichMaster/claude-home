#!/usr/bin/env python
"""Probe: power-outage schedule for our grid queue (the operator's own API).

The schedule is published by the distribution operator and read by its own site from
`api.loe.lviv.ua/api/menus?type=photo-grafic`: one menu whose items `Today` and `Tomorrow`
carry the day's group lines as HTML. The queue from config (`probes.loe.queue`) is the group
name, so the line for that group is the answer (t1289). Queue, source URL and TTL come from
config.json; LOE_CHERGA still overrides the queue for a one-off run.

Parsing is pure (`schedule`), so a day is tested from a stored response with no network.
"""
import datetime
import html
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from noosconf import conf


def lines_of(raw):
    """The visible lines of one `rawHtml` block, in order."""
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", raw or "", flags=re.S)
    t = re.sub(r"<[^>]+>", "\n", t)
    return [x.strip() for x in html.unescape(t).split("\n") if x.strip()]


def menus(payload):
    """The menu list, whichever envelope the operator served it in.

    With `jsonld=1` the API answers a Hydra collection, without it a bare JSON array of the
    same menus — and the array form reaches the probe even though the configured URL asks for
    the other one, which used to crash it outright (t1358). Anything else yields nothing, so
    the caller reports a missing schedule instead of raising.
    """
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        got = payload.get("hydra:member")
        return got if isinstance(got, list) else []
    return []


def item(payload, name):
    """The menu item named `name`, or None. The payload holds a single menu."""
    for member in menus(payload):
        if not isinstance(member, dict):
            continue
        items = member.get("menuItems")
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict) and it.get("name") == name:
                return it
    return None


def day_of(lines):
    """The date the schedule is for, from its heading, or None if it has none."""
    for x in lines[:4]:
        m = re.search(r"на\s+(\d{2})\.(\d{2})\.(\d{4})", x)
        if m:
            d, mo, y = (int(g) for g in m.groups())
            try:
                return datetime.date(y, mo, d)
            except ValueError:
                return None
    return None


def updated_at(lines):
    """When the operator says the information is current as of, verbatim."""
    for x in lines[:4]:
        m = re.search(r"станом на\s+(.+?)\s*$", x)
        if m:
            return m.group(1).rstrip(".")
    return ""


def windows(lines, queue):
    """Every outage window the schedule gives our queue, in order.

    A group line reads «Група 4.1. Електроенергії немає з 19:00 до 21:00.» and may name
    more than one window; a group with power all day has none.
    """
    out = []
    head = re.compile(r"Груп[ае]\s*" + re.escape(queue) + r"(?!\d)", re.I)
    for x in lines:
        if not head.match(x):
            continue
        out += re.findall(r"з\s*(\d{1,2}:\d{2})\s*до\s*(\d{1,2}:\d{2})", x)
    return [(a.rjust(5, "0"), b.rjust(5, "0")) for a, b in out]


def human(delta):
    m = int(delta.total_seconds() // 60)
    return f"{m} хв" if m < 60 else f"{m // 60} год {m % 60:02d} хв"


def state_of(intervals, now):
    """Where the moment stands among the day's windows — the question that matters."""
    def at(hm):
        h, m = map(int, hm.split(":"))
        return now.replace(hour=h % 24, minute=m, second=0, microsecond=0) + (
            datetime.timedelta(days=1) if h >= 24 else datetime.timedelta())

    for a, b in intervals:
        if at(a) <= now < at(b):
            return f"зараз без світла, увімкнуть о {b} (через {human(at(b) - now)})"
        if now < at(a):
            return f"вимкнуть о {a} (через {human(at(a) - now)}), до {b}"
    return "на сьогодні відключення вже минули" if intervals else ""


def as_text(intervals):
    return ", ".join(f"{a}-{b}" for a, b in intervals)


def schedule(payload, queue, now, ttl=None):
    """The probe's record for one moment, from one API response. Pure."""
    ttl = conf("probes.loe.ttl", 1800) if ttl is None else ttl
    today = item(payload, "Today")
    if today is None:
        return {"id": "loe", "ok": False, "severity": "warn",
                "text": "Графік недоступний: у відповіді немає розділу з графіком",
                "ttl": 300}

    lines = lines_of(today.get("rawHtml"))
    # an empty body says nothing about the day — "no outages" from it would be a
    # confident false all-clear (t1290)
    if not lines:
        return {"id": "loe", "ok": False, "severity": "warn",
                "text": "Графік недоступний: розділ з графіком порожній",
                "ttl": 300}
    day = day_of(lines)
    value = {"cherga": queue, "schedule": "", "intervals": [],
             "updated": updated_at(lines), "day": day.isoformat() if day else ""}

    tom = item(payload, "Tomorrow")
    tom_lines = lines_of(tom.get("rawHtml")) if tom else []
    tom_windows = windows(tom_lines, queue) if tom_lines else []
    tom_day = day_of(tom_lines) if tom_lines else None
    if tom_lines:
        value["tomorrow"] = {"day": tom_day.isoformat() if tom_day else "",
                             "intervals": tom_windows,
                             "schedule": as_text(tom_windows)}

    intervals = windows(lines, queue)

    # a schedule for another date says nothing about today, and saying it does is the
    # one failure that matters here
    if day and day != now.date():
        # before the operator rotates the items, the current day sits under
        # Tomorrow — serve it rather than deny a schedule we are holding (t1291)
        if tom_day == now.date():
            value["day"] = tom_day.isoformat()
            value.pop("tomorrow", None)
            intervals = tom_windows
        else:
            return {"id": "loe", "ok": True, "severity": "info", "value": value,
                    "text": (f"Світло: графік на сьогодні ще не опублікували — "
                             f"на руках інша дата, {day.strftime('%d.%m.%Y')} "
                             f"(черга {queue})"),
                    "ttl": 300}
    value["intervals"] = intervals
    value["schedule"] = as_text(intervals)
    if not intervals:
        return {"id": "loe", "ok": True, "severity": "info", "value": value,
                "text": f"Світло: відключень на сьогодні не заплановано (черга {queue})",
                "ttl": ttl}

    state = state_of(intervals, now)
    return {"id": "loe", "ok": True, "severity": "warn", "value": value,
            "text": f"Світло: {state}. Сьогодні {value['schedule']}", "ttl": ttl}


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                               "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def run(queue, now, url=None):
    try:
        payload = fetch(url or conf("probes.loe.url"))
        return schedule(payload, queue, now)
    except Exception as e:
        return {"id": "loe", "ok": False, "severity": "warn",
                "text": f"Графік недоступний: {e}", "ttl": 300}


if __name__ == "__main__":
    cherga = os.environ.get("LOE_CHERGA", conf("probes.loe.queue"))
    print(json.dumps(run(cherga, datetime.datetime.now()), ensure_ascii=False))
