#!/usr/bin/env python
"""Probe: the mood of the day — today's horoscope, as it was already read.

Reads nothing new and calls no model: the reading is produced once a morning by
`status/mood.py` (timer `noos-mood`) and cached in `astro.state`. This probe only shows
it, so `/mood`, the digest and the watcher can repeat the day's resolution without
paying for a second reading.

A state file from an earlier day means the morning run has not happened yet — `ok` stays
true (a missing horoscope is not a fault), the text says so.
"""
import json, re, sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from noosconf import conf, path

TTL = conf("astro.ttl", 1800)

# mood2.MARK, duplicated: the probe must stay a light script and cannot import the pipeline
# (it pulls in the ephemeris stack). The markers tie a claim to its position in the log —
# mood2's own sender strips them before anything is spoken, and so must this (t1284).
MARK = re.compile(r"[ \t]*\[[pw]\d+(?:[ \t]*,[ \t]*[pw]\d+)*\]")

def v2_reading(today: str) -> str:
    """Today's delivered reading is v2 since 2026-11-12 (`status/mood2.py`); nothing writes
    a v1 summary any more, and the 08:20 bio run re-dates v1 with summary="" — so reading
    only v1 here answered «ще не читався» every day, hours after the reading went out
    (t1277, the probe-side twin of t1268/t1273). A torn or stale file reads as "no v2",
    falling back to v1; ОСНОВА is the audit trail and is never shown (t1154)."""
    f = path("astro2.state", "status/state/astro2/mood-v2.json")
    try:
        st = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if st.get("day") != today:
        return ""
    head = str(st.get("reading") or "").split("ОСНОВА")[0]
    return MARK.sub("", head).strip()


try:
    today = datetime.now(ZoneInfo(conf("astro.tz", "Europe/Kyiv"))).date().isoformat()
    body2 = v2_reading(today)
    f = path("astro.state")
    st = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}

    if body2:
        out = {"id": "mood", "ok": True, "severity": "info",
               "value": {"day": today, "fresh": True},
               "text": body2, "ttl": TTL}
    elif st.get("day") != today:
        out = {"id": "mood", "ok": True, "severity": "info",
               "value": {"day": st.get("day"), "fresh": False},
               "text": "Прогноз на сьогодні ще не читався", "ttl": TTL}
    else:
        # Astrology only. The biorhythms have their own probe (`bio`, t1061): appending the
        # three figures here was the one place in the system that merged the two readings
        # back into one, which is exactly what the owner asked not to happen — merged, it
        # stops being visible which claim came from where.
        body = (st.get("summary") or "").strip()
        out = {"id": "mood", "ok": True, "severity": "info",
               "value": {"day": st["day"], "fresh": bool(body)},
               "text": body or "Прогноз на сьогодні ще не читався", "ttl": TTL}
except Exception as e:
    out = {"id": "mood", "ok": False, "severity": "warn", "value": None,
           "text": f"Прогноз недоступний: {e}", "ttl": 300}

print(json.dumps(out, ensure_ascii=False))
