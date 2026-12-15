"""The digest's spoken power state, as a pure function (t1354).

digest.py is a script that runs every probe at import, so this lives here to be importable
by tests. Two defects it closes: `strptime("24:00")` died during an evening window ending
at midnight (the operator does publish 24:00 — loe.py's state_of() handles h >= 24), and
the state was built from intervals[0] alone, so a day with two windows got a false
all-clear between and inside the second one.
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import uk_num as u                                                      # noqa: E402


def _dt(hhmm):
    """A clock string as a datetime, tolerating the operator's 24:00 end-of-day."""
    h, m = hhmm.split(":")
    base = datetime.strptime(f"{int(h) % 24:02d}:{m}", "%H:%M")
    return base + timedelta(days=1) if int(h) >= 24 else base


def lines(iv, hm, cherga="", updated=""):
    """Spoken lines for the loe section: the current state, the whole schedule, the update.

    `iv` is the probe's list of (start, end) clock strings, sorted; `hm` is now as HH:MM.
    """
    s = []
    cur = next(((a, b) for a, b in iv if a <= hm < b), None)
    nxt = next(((a, b) for a, b in iv if hm < a), None)
    if cur:
        left = int((_dt(cur[1]) - _dt(hm)).total_seconds()) // 60
        s.append(f"Зараз світла немає. Увімкнуть {u.at_time(cur[1])}, "
                 f"це через {u.minutes(left)}.")
    elif nxt:
        left = int((_dt(nxt[0]) - _dt(hm)).total_seconds()) // 60
        s.append(f"Світло вимкнуть {u.at_time(nxt[0])}, це через {u.minutes(left)}, "
                 f"і буде відсутнє {u.from_to(nxt[0], nxt[1])}.")
    else:
        s.append("Сьогоднішні відключення вже минули.")
    sched = ", ".join(u.from_to(a, b) for a, b in iv)
    s.append(f"Графік на сьогодні: {sched}, черга {u.cherga(cherga)}.")
    if updated:
        s.append(f"Графік оновлювали {u.at_time(updated)}.")
    return s
