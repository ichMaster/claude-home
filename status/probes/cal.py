#!/usr/bin/env python
"""Probe: what the calendar holds from now until the end of the next day.

The file is called cal.py rather than calendar.py on purpose: the latter shadows the
stdlib calendar module and breaks the urllib import.

The source is the "secret address in iCal format" from Google Calendar settings
(Calendar settings -> Integrate calendar -> Secret address in iCal format), kept in
`~/claude-home/.env.calendar`, one line per calendar:
    CAL_особистий=https://calendar.google.com/calendar/ical/.../basic.ics
    CAL_сімейні=https://calendar.google.com/calendar/ical/.../basic.ics

No OAuth: a plain HTTPS request, so it works in headless sessions too. Recurring
events are expanded through RRULE (python-dateutil).
"""
import json, re, sys
from urllib.request import urlopen
from datetime import datetime, timedelta, date
from pathlib import Path
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from noosconf import conf, path

HOME = path("paths.home")
ENV = HOME / ".env.calendar"
TZ = ZoneInfo("Europe/Kyiv")
HORIZON_DAYS = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 1


def out(**kw):
    kw.setdefault("id", "cal")
    kw.setdefault("ttl", 900)
    print(json.dumps(kw, ensure_ascii=False))
    sys.exit(0)


def env():
    cals = {}
    if ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and line.startswith("CAL_") and "=" in line:
                k, v = line.split("=", 1)
                cals[k[4:].strip()] = v.strip().strip('"').strip("'")
    return cals


def unfold(text):
    """In iCal long lines are folded with a leading space on the next line."""
    return re.sub(r"\r?\n[ \t]", "", text)


def _parse_aware(value, params):
    """DTSTART/DTEND -> (aware datetime in ITS OWN zone, all-day?). The recurrence
    expansion needs the source zone: dateutil holds dtstart's wall clock constant in its
    tzinfo, so a 09:00 New York weekly expanded from a Kyiv-converted dtstart drifts an
    hour for the weeks the two DST calendars disagree (t1270)."""
    # the token, not the substring: VALUE=DATE-TIME is a timed event spelled out loud, and
    # reading it as all-day made strptime raise and took the whole calendar down (t1180)
    if re.search(r"VALUE=DATE(?!-)", params) or re.fullmatch(r"\d{8}", value):
        d = datetime.strptime(value, "%Y%m%d").replace(tzinfo=TZ)
        return d, True
    tzid = None
    m = re.search(r"TZID=([^:;]+)", params)
    if m:
        try:
            tzid = ZoneInfo(m.group(1))
        except Exception:
            tzid = None
    if value.endswith("Z"):
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=ZoneInfo("UTC"))
    else:
        dt = datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=tzid or TZ)
    return dt, False


def parse_dt(value, params):
    """DTSTART/DTEND -> (datetime in the local zone, whether it is all-day)."""
    dt, allday = _parse_aware(value, params)
    return dt.astimezone(TZ), allday


def until_utc(rule):
    """Normalise UNTIL so dateutil accepts it against a timezone-aware DTSTART (t1181).

    RFC 5545 makes UNTIL match DTSTART's value type, so Google exports a recurring all-day
    event with a date-form UNTIL — which rrulestr refuses once parse_dt has made dtstart
    aware, and the whole series used to collapse to its first occurrence. A date-form UNTIL
    becomes the end of that day in local time (the final day stays inclusive), a naive
    datetime UNTIL is read as local time; both leave as UTC with the Z suffix. An already
    UTC UNTIL passes through.
    """
    m = re.search(r"(UNTIL=)(\d{8}(?:T\d{6})?)(?=;|$)", rule)
    if not m:
        return rule
    v = m.group(2)
    if len(v) == 8:
        dt = datetime.strptime(v, "%Y%m%d").replace(hour=23, minute=59, second=59, tzinfo=TZ)
    else:
        dt = datetime.strptime(v, "%Y%m%dT%H%M%S").replace(tzinfo=TZ)
    stamp = dt.astimezone(ZoneInfo("UTC")).strftime("%Y%m%dT%H%M%SZ")
    return rule[:m.start(2)] + stamp + rule[m.end(2):]


def events(ics, lo, hi):
    """Events overlapping [lo, hi): plain ones plus expanded recurrences."""
    res, blocks, moved = [], [], set()
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", unfold(ics), re.S):
        fields = {}
        for line in block.strip().splitlines():
            if ":" not in line:
                continue
            name, value = line.split(":", 1)
            key = name.split(";")[0].upper()
            if key == "EXDATE":
                # Google writes one EXDATE line per deleted occurrence and RFC 5545 allows
                # the repeat; first-wins resurrected every deletion after the first (t1182)
                fields.setdefault("EXDATE", []).append((name[len(key):], value.strip()))
            else:
                fields.setdefault(key, (name[len(key):], value.strip()))
        blocks.append(fields)
        # a moved occurrence arrives as its own VEVENT carrying RECURRENCE-ID; the master's
        # RRULE still yields the old time, so that occurrence has to be dropped from the
        # expansion or the meeting is listed at both times (t1175)
        if "RECURRENCE-ID" in fields and "UID" in fields:
            try:
                rp, rv = fields["RECURRENCE-ID"]
                moved.add((fields["UID"][1], parse_dt(rv, rp)[0]))
            except Exception:
                pass
    for fields in blocks:
        if "DTSTART" not in fields:
            continue
        if (fields.get("STATUS") or ("", ""))[1] == "CANCELLED":
            continue
        summary = (fields.get("SUMMARY") or ("", "(без назви)"))[1]
        loc = (fields.get("LOCATION") or ("", ""))[1]
        try:
            sp, sv = fields["DTSTART"]
            start, allday = parse_dt(sv, sp)
            # RFC 5545 §3.6.1: with no DTEND an all-day event lasts one day — the one-hour
            # default made it vanish after 01:00, the bug class t1296 fixed in noos_blocks (t1299)
            dur = timedelta(days=1) if allday else timedelta(hours=1)
            if "DTEND" in fields:
                ep, ev = fields["DTEND"]
                end, _ = parse_dt(ev, ep)
                dur = end - start
        except Exception:
            # one event a third-party emitter garbled must not take the whole calendar
            # down — the rest of the feed stays visible (t1375, the t1180 crash class)
            continue

        starts = []
        if "RRULE" in fields:
            rule = fields["RRULE"][1]
            uid = (fields.get("UID") or ("", ""))[1]
            try:
                excl = set()
                for exp, exv in fields.get("EXDATE") or []:
                    for part in exv.split(","):
                        excl.add(parse_dt(part.strip(), exp)[0])
                # expand in the source zone, then convert each occurrence (t1270)
                src_start, _ = _parse_aware(sv, sp)
                for occ in rrulestr(until_utc(rule), dtstart=src_start).between(
                        lo - dur, hi, inc=True):
                    occ = occ.astimezone(TZ)
                    if occ not in excl and (uid, occ) not in moved:
                        starts.append(occ)
            except Exception:
                starts = [start]
        else:
            starts = [start]

        for s in starts:
            if s + dur > lo and s < hi:
                res.append({"start": s, "allday": allday,
                            "summary": summary, "loc": loc})
    return res


def noos_blocks(lo, hi):
    """Blocks booked in the Noos calendar, read from the task log rather than the
    calendar itself: the log is always local, the calendar needs a connector."""
    store = path("paths.home") / "tasks"
    sys.path.insert(0, str(store))
    try:
        from store import state  # type: ignore
    except Exception:
        return []
    items = []
    for tid, t in state().items():
        if t.get("status") != "open":
            continue
        for e in t.get("events") or []:
            try:
                start = datetime.fromisoformat(e["start"])
            except Exception:
                continue
            if start.tzinfo is None:
                start = start.replace(tzinfo=TZ)
            allday = len(e["start"]) <= 10
            # the booked end decides the overlap — assuming an hour hid every all-day
            # mirror after 01:00 and every running block past its first hour (t1296)
            try:
                end = datetime.fromisoformat(e["end"])
                if end.tzinfo is None:
                    end = end.replace(tzinfo=TZ)
            except Exception:
                end = None
            if end is None or end <= start:
                end = start + (timedelta(days=1) if allday else timedelta(hours=1))
            if end > lo and start < hi:
                items.append({"start": start, "allday": allday, "cal": "Noos",
                              "summary": t["title"], "loc": ""})
    return items


def day_word(d, today):
    """The spoken day label: today, tomorrow, or the start date — a block that began
    days ago and is still running must not read «завтра» (t1300)."""
    if d == today:
        return "сьогодні"
    if d == today + timedelta(days=1):
        return "завтра"
    return d.strftime("%d.%m")


def main():
    """The probe itself — guarded so tests can import the parser without running it (t1175)."""
    cals = env()
    if not cals:
        # no iCal addresses configured: still show what Noos itself booked
        now0 = datetime.now(TZ)
        hi0 = (now0 + timedelta(days=HORIZON_DAYS)).replace(hour=23, minute=59, second=59)
        mine = sorted(noos_blocks(now0, hi0), key=lambda e: e["start"])
        if mine:
            def lbl(e):
                day = day_word(e["start"].date(), now0.date())
                when = day if e["allday"] else f"{day} {e['start']:%H:%M}"
                return f"  • {when} — {e['summary']} [Noos]"
            out(ok=True, severity="info",
                value={"count": len(mine), "source": "tasks",
                       "items": [{"start": e["start"].isoformat(), "summary": e["summary"],
                                  "cal": "Noos"} for e in mine]},
                text="\n".join([f"Календар Noos: {len(mine)} подій"] + [lbl(e) for e in mine[:10]]))
        out(ok=False, severity="warn", ttl=3600,
            text="Календар: немає адрес. Поклади секретні iCal-посилання у "
                 "~/claude-home/.env.calendar рядками CAL_назва=https://...")

    now = datetime.now(TZ)
    hi = (now + timedelta(days=HORIZON_DAYS)).replace(hour=23, minute=59, second=59)
    items, broken = [], []

    for name, url in cals.items():
        try:
            with urlopen(url, timeout=25) as r:
                ics = r.read().decode("utf-8", "replace")
            for e in events(ics, now, hi):
                e["cal"] = name
                items.append(e)
        except Exception as e:
            broken.append(f"{name}: {e}")

    items += noos_blocks(now, hi)        # the Noos calendar comes from the task log
    items.sort(key=lambda e: e["start"])

    def label(e):
        s = e["start"]
        day = day_word(s.date(), now.date())
        when = day if e["allday"] else f"{day} {s:%H:%M}"
        tail = f" ({e['loc']})" if e["loc"] else ""
        return f"  • {when} — {e['summary']}{tail}"

    if not items:
        text = f"Календар: до кінця {'завтра' if HORIZON_DAYS else 'дня'} нічого"
        sev = "quiet"
    else:
        text = "\n".join([f"Календар: {len(items)} подій"] + [label(e) for e in items[:10]])
        sev = "info"
    if broken:
        text += "\n  ! не прочитано — " + "; ".join(broken)

    out(ok=not broken, severity=sev,
        value={"count": len(items),
               "items": [{"start": e["start"].isoformat(), "summary": e["summary"],
                          "cal": e["cal"], "allday": e["allday"]} for e in items[:20]],
               "errors": broken},
        text=text)


if __name__ == "__main__":
    main()
