#!/usr/bin/env python
"""Noos tasks: an event log in tasks/tasks.jsonl, state rebuilt by replaying it.

  store.py add "полагодити індексацію до п'ятниці" [--project noos] [--min 90] [--deep] [--block]
  store.py add "перебрати акваріум на вихідних"     — період, без блоку в календарі
  store.py block <id> on|off        — чи ставити цю задачу блоком у календар Noos
  store.py link <id> <event_id> <початок> <кінець>   — прив'язати створену подію
  store.py unlink <id> <event_id>   — відв'язати (після видалення події)
  store.py events [<id>]            — показати події задач
  store.py list [--all]
  store.py done <id|частина назви>
  store.py defer <id|частина назви> "завтра"
  store.py edit <id> [--title "нова назва"] [--project x] [--min 90]
  store.py cancel <id|частина назви>
  store.py start <id|частина назви> — почав робити: пишемо факт у журнал
  store.py stop  <id|частина назви> — закінчив або відклав; рахуємо витрачений час
  store.py spent [<id>]             — план проти факту
  store.py similar "текст"          — скільки насправді займали схожі задачі
  store.py md                       — перезібрати tasks/open.md

The file is append-only: a correction is a new event, never an edit of an old one.
"""
import fcntl, json, re, sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from noosconf import conf, path

HOME = path("paths.home")
LOG = HOME / "tasks" / "tasks.jsonl"
VIEW = HOME / "tasks" / "open.md"

DAYS = {"понеділок": 0, "понеділка": 0, "пн": 0, "вівторок": 1, "вівторка": 1, "вт": 1,
        "середа": 2, "середу": 2, "середи": 2, "ср": 2,
        "четвер": 3, "четверга": 3, "чт": 3,
        "п'ятниця": 4, "п'ятницю": 4, "пʼятницю": 4, "п'ятниці": 4, "пʼятниці": 4, "пт": 4,
        "субота": 5, "суботу": 5, "суботи": 5, "сб": 5,
        "неділя": 6, "неділю": 6, "неділі": 6, "нд": 6}
MONTHS = {"січня": 1, "лютого": 2, "березня": 3, "квітня": 4, "травня": 5, "червня": 6,
          "липня": 7, "серпня": 8, "вересня": 9, "жовтня": 10, "листопада": 11, "грудня": 12}


def parse_period(text):
    """-> (period or None, text without the phrase). Period: (kind, start, end)."""
    low, t = text.lower(), text
    today = date.today()

    def cut(pattern):
        nonlocal t
        t = re.sub(pattern, " ", t, count=1, flags=re.I).strip(" ,.-")

    nxt_wknd = r"\b(на\s+)?наступн(?:их|і|ого|ий)\s+(вихідних|вихідні|вікенд(?:[іау])?)\b"
    if re.search(nxt_wknd, low):
        # «наступних вихідних» — вихідні наступного тижня, у пару до «наступного
        # тижня»; без модифікатора субота в суботу лишається тією, що триває (t1322)
        mon = today + timedelta(days=7 - today.weekday())
        sat = mon + timedelta(days=5)
        cut(nxt_wknd)
        return ("вихідні", sat, sat + timedelta(days=1)), t
    if re.search(r"\b(на\s+)?(вихідних|вікенд[іа]?|вихідні)\b", low):
        # неділя: «на вихідних» — ті, що тривають, не наступні (t1233)
        if today.weekday() == 6:
            sat = today - timedelta(days=1)
        else:
            sat = today + timedelta(days=(5 - today.weekday()) % 7)
        cut(r"\b(на\s+)?(вихідних|вікенд[іа]?|вихідні)\b")
        return ("вихідні", sat, sat + timedelta(days=1)), t
    if re.search(r"\bнаступного\s+тижня\b", low):
        mon = today + timedelta(days=7 - today.weekday())
        cut(r"\bнаступного\s+тижня\b")
        return ("тиждень", mon, mon + timedelta(days=6)), t
    if re.search(r"\b(цього\s+)?тижня\b", low):
        cut(r"\b(цього\s+)?тижня\b")
        end = today + timedelta(days=6 - today.weekday())
        if end <= today:                      # неділя: «цього тижня» = наступні сім днів
            end = today + timedelta(days=7)
        return ("тиждень", today, end), t
    if re.search(r"\bнаступного\s+місяця\b", low):
        first = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        after = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        cut(r"\bнаступного\s+місяця\b")
        return ("місяць", first, after - timedelta(days=1)), t
    if re.search(r"\b(цього\s+)?місяця\b", low):
        nxt = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        cut(r"\b(цього\s+)?місяця\b")
        return ("місяць", today, nxt - timedelta(days=1)), t
    return None, t


def parse_due(text):
    """-> (date or None, text without the time phrase). Parses Ukrainian wordings."""
    t = text
    low = t.lower()
    today = date.today()

    def cut(pattern):
        nonlocal t
        t = re.sub(pattern, " ", t, count=1, flags=re.I).strip(" ,.-")

    def cut_span(match):
        """Cut exactly the matched phrase, not the first match of the pattern elsewhere."""
        nonlocal t
        a, b = match.span()
        t = (t[:a] + " " + t[b:]).strip(" ,.-")
        t = re.sub(r"\s{2,}", " ", t)

    m = re.search(r"\b(сьогодні)\b", low)
    if m:
        cut(r"\bсьогодні\b"); return today, t
    m = re.search(r"\b(завтра)\b", low)
    if m:
        cut(r"\bзавтра\b"); return today + timedelta(days=1), t
    m = re.search(r"\b(післязавтра)\b", low)
    if m:
        cut(r"\bпіслязавтра\b"); return today + timedelta(days=2), t
    # the whole word, not the stem: a stem-only cut left «ів» in the title, and the
    # singulars («день», «тиждень») carry no contiguous stem at all, so they parsed
    # nothing (t1183)
    m = re.search(r"через\s+(\d+)\s+(день|дн(?:і|ів|я|и)?|тиждень|тижн(?:і|ів|и)?)\b", low)
    if m:
        n = int(m.group(1)) * (7 if m.group(2).startswith("тиж") else 1)
        cut_span(m); return today + timedelta(days=n), t
    m = re.search(r"\b(?:до|у|в|на)\s+(\d{1,2})\s+(" + "|".join(MONTHS) + r")\b", low)
    if m:
        d, mo = int(m.group(1)), MONTHS[m.group(2)]
        y = today.year + (1 if (mo, d) < (today.month, today.day) else 0)
        try:                    # «до 31 листопада» — a number, not a date, like t1048
            when = date(y, mo, d)
        except ValueError:
            when = None
        if when:
            cut_span(m); return when, t
    # every dotted candidate is tried, not only the first: an impossible «31.11» standing
    # before a valid «20.12» used to swallow the deadline entirely (t1184)
    for m in re.finditer(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b", low):
        # a pair after a Latin word is a version («python 2.7», «v1.2»), and one before a
        # measure word is a decimal («10.5 тис») — both passed the possible-date check and
        # became confident wrong deadlines with a mutilated title (t1215). A Latin word
        # before a genuine date now reads as no-date: tasks here are Ukrainian, and a
        # silent wrong deadline costs more than an unparsed one (the t1048 principle).
        # the version words are listed in Cyrillic too: voice arrives transcribed, so
        # «реліз 3.12» and «до версії 2.5» bypassed the Latin-only guard (t1225). Only
        # version-naming words — a generic Cyrillic word before a date is the normal
        # way to date a task («зустріч 20.12»).
        # and a pair after the time preposition «о/об» is a clock time («о 9.05»), which
        # otherwise lands as a confident date next year with the time cut from the title;
        # word-bounded, so «кіно 20.12» stays a dated task (t1258). «в/у» are the same
        # phrasing in transcribed voice («нарада в 9.05»), while «на» is left alone:
        # «перенеси на 9.05» can legitimately mean the ninth of May (t1263)
        if re.search(r"(?:[a-z][\w.-]*|верс\w*|реліз\w*|пітон\w*|пайтон\w*|\bоб?|\b[ву])\s*$",
                     low[:m.start()]):
            continue
        # stems with \w*, not bare abbreviations: «тис\b» missed «тисяч», and the time
        # units («1.5 години») were not listed at all (t1216); the duration units
        # («1.5 дня», «2.5 тижні») and the short forms год/хв/сек neither (t1224).
        # a candidate with an explicit year can never be a decimal, and the stems stay
        # off the nominatives a decimal never governs — «день», «тиждень», «хвіртку»
        # after a real date are the sentence going on, not a measure (t1232)
        if not m.group(3) and re.match(
            r"\s*(?:тис\w*|млн|мільйон\w*|млрд|мільярд\w*|грн|грив\w*|кг|кілограм\w*"
            r"|км|кілометр\w*|мм|см|метр\w*|год\w*|хв\b|хвилин\w*|сек\w*"
            r"|дн\w*|тижн\w*|місяц\w*|рок\w*|рік"
            r"|відсотк\w*|процент\w*|%)",
            low[m.end():],
        ):
            continue
        d, mo = int(m.group(1)), int(m.group(2))
        y = int(m.group(3) or today.year)
        y += 2000 if y < 100 else 0
        # no explicit year: a date already past means next year, exactly like the
        # month-name branch above — «до 15.01» in November is January coming (t1088)
        if not m.group(3) and (mo, d) < (today.month, today.day):
            y += 1
        try:
            when = date(y, mo, d)
        except ValueError:      # «python 3.14», «31.11» — a number, not a date (t1048)
            continue
        cut_span(m); return when, t
    m = re.search(r"\b(?:до|у|в|на)\s+(" + "|".join(map(re.escape, DAYS)) + r")\b", low)
    if m:
        want = DAYS[m.group(1)]
        ahead = (want - today.weekday()) % 7 or 7
        cut_span(m); return today + timedelta(days=ahead), t
    return None, t


# Commands that write. Read-only ones (list, spent, …) take no lock, so a hung writer
# can never block the probes.
MUTATORS = {"add", "done", "cancel", "defer", "edit", "block", "start", "stop",
            "link", "unlink", "md"}


def writer_lock():
    """One writer at a time (t1076): next_id is a read-modify-write over the log, and two
    overlapping adds both minted the same id — the earlier task stayed in the log but
    vanished from state. Blocking flock, held until the process exits; the callers'
    subprocess timeouts are the backstop."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    f = (LOG.parent / ".lock").open("w")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def append(rec):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    rec["ts"] = datetime.now().astimezone().isoformat(timespec="seconds")
    # A crash mid-append leaves a tail with no newline; writing onto it would
    # merge two events into one unparseable line that replay skips (t1265).
    prefix = ""
    if LOG.exists() and LOG.stat().st_size:
        with LOG.open("rb") as f:
            f.seek(-1, 2)
            if f.read(1) != b"\n":
                prefix = "\n"
    with LOG.open("a", encoding="utf-8") as f:
        f.write(prefix + json.dumps(rec, ensure_ascii=False) + "\n")


def state():
    """Replay the event log into current state."""
    tasks = {}
    if not LOG.exists():
        return tasks
    for line in LOG.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if not isinstance(e, dict):
            # valid JSON that is not an object (null, a number, a list) has no .get —
            # the same skip-and-warn convention as a malformed event (t1331)
            print(f"журнал задач: пропускаю не-об'єктний рядок: {line[:80]}",
                  file=sys.stderr)
            continue
        tid, op = e.get("id"), e.get("op")
        try:
            _apply(tasks, tid, op, e)
        except (KeyError, TypeError) as exc:
            # one malformed-but-valid line must not brick every replay: the log is
            # append-only, so a crash here is permanent — skip and warn, the same
            # convention facts.py got in t1313 (t1329)
            print(f"журнал задач: пропускаю подію без поля {exc}: {line[:80]}",
                  file=sys.stderr)
    return tasks


def _check_values(e):
    """Raise TypeError on a value that would crash fmt()/minutes() after replay (t1341).

    The ids and titles are guarded (t1329/t1331/t1332/t1337), but a non-ISO due, a string
    period, an int runs or a null link bound passed replay and then crashed every list,
    md, spent and post-append write_view — permanently, the log being append-only.
    """
    due = e.get("due")
    if due is not None:
        if not isinstance(due, str):
            raise TypeError("due")
        try:
            date.fromisoformat(due)
        except ValueError:
            raise TypeError("due")
    period = e.get("period")
    if period is not None:
        if not (isinstance(period, list) and len(period) == 3
                and all(isinstance(x, str) for x in period)):
            raise TypeError("period")
        try:
            date.fromisoformat(period[1]); date.fromisoformat(period[2])
        except ValueError:
            raise TypeError("period")
    for key in ("runs", "events"):
        if e.get(key) is not None and not isinstance(e[key], list):
            raise TypeError(key)
    # the elements too: a null or shapeless one passes the list check and then crashes
    # fmt()'s evs comprehension / min(e["start"]) permanently, the log being append-only (t1346)
    for r in e.get("runs") or []:
        if not (isinstance(r, dict) and isinstance(r.get("from"), str)
                and (r.get("to") is None or isinstance(r["to"], str))):
            raise TypeError("runs")
    for ev in e.get("events") or []:
        # "event" too: remind.py subscripts it on every 5-minute tick, so one accepted
        # key-less element stops all nudges permanently (t1349)
        if not (isinstance(ev, dict) and isinstance(ev.get("event"), str)
                and isinstance(ev.get("start"), str)
                and isinstance(ev.get("end"), str)
                and (ev.get("calendar") is None or isinstance(ev["calendar"], str))
                and (ev.get("kind") is None or isinstance(ev["kind"], str))):
            raise TypeError("events")
    # ts: done/cancel store it raw as `closed`, which fmt() and the panel board slice
    # [:10] on every render — a non-string one bricks them permanently (t1351)
    if e.get("ts") is not None and not isinstance(e["ts"], str):
        raise TypeError("ts")
    # estimate: stop does `spent - est` on it, so a string passed by add/edit crashes
    # every later stop of that task after the clock already stopped (t1351)
    est = e.get("estimate")
    if est is not None and (isinstance(est, bool) or not isinstance(est, (int, float))):
        raise TypeError("estimate")


def _apply(tasks, tid, op, e):
    """Apply one replayed event; raises KeyError/TypeError on a malformed line."""
    if op == "add":
        if not isinstance(tid, str):
            # a null/numeric id would poison state: next_id() fullmatches every key (t1332)
            raise TypeError("id")
        created = e["ts"]           # before the insert: a half-added task must not survive
        _check_values(e)
        if not isinstance(e["title"], str):
            # no title: list/find would KeyError on the task (t1332); a null/numeric one
            # would crash find() on .lower() for every by-title lookup (t1337)
            raise TypeError("title")
        tasks[tid] = {k: v for k, v in e.items() if k not in ("op",)}
        tasks[tid]["status"] = "open"
        tasks[tid]["created"] = created
    elif tid in tasks:
        if op == "done":
            _check_values(e)       # never called here before — a non-string ts slipped in (t1351)
            tasks[tid]["status"] = "done"; tasks[tid]["closed"] = e["ts"]
        elif op == "cancel":
            _check_values(e)
            tasks[tid]["status"] = "cancelled"; tasks[tid]["closed"] = e["ts"]
        elif op == "defer":
            _check_values(e)       # before any mutation: a half-applied defer must not survive
            tasks[tid]["due"] = e.get("due"); tasks[tid]["status"] = "open"
            if "period" in e:      # old defer events carry no period key (t1075)
                tasks[tid]["period"] = e["period"]
        elif op == "start":
            runs = tasks[tid].setdefault("runs", [])
            # a second start on a running task is a no-op: stop/done close only the
            # last run, so a second open run would count time forever (t1166)
            if not (runs and runs[-1]["to"] is None):
                runs.append({"from": e["ts"], "to": None})
            tasks[tid]["running"] = True
        elif op == "stop":
            runs = tasks[tid].setdefault("runs", [])
            if runs and runs[-1]["to"] is None:
                runs[-1]["to"] = e["ts"]
            tasks[tid]["running"] = False
        elif op == "link":
            if not (isinstance(e["start"], str) and isinstance(e["end"], str)):
                # a null bound crashes every event listing with a NoneType subscript (t1341)
                raise TypeError("start/end")
            tasks[tid].setdefault("events", []).append(
                {"event": e["event"], "start": e["start"], "end": e["end"],
                 "calendar": e.get("calendar", "noos"),
                 "kind": e.get("kind", "plan")})      # plan = booked, fact = happened
        elif op == "unlink":
            tasks[tid]["events"] = [x for x in tasks[tid].get("events", [])
                                    if x["event"] != e["event"]]
        elif op == "block":
            tasks[tid]["block"] = bool(e.get("block"))
        elif op == "edit":
            if "title" in e and not isinstance(e["title"], str):
                # a null title here would poison a healthy task the same way (t1337)
                raise TypeError("title")
            _check_values(e)
            tasks[tid].update({k: v for k, v in e.items()
                               if k in ("title", "project", "due", "estimate",
                                        "energy", "period", "block")})


def next_id(tasks):
    n = 1 + max([int(k[1:]) for k in tasks if re.fullmatch(r"t\d+", k)] or [0])
    return f"t{n:03d}"


def find(tasks, needle):
    if needle in tasks:
        return needle
    hits = [k for k, v in tasks.items()
            if needle.lower() in v["title"].lower() and v["status"] == "open"]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        sys.exit(f"не знайшов задачу: {needle}")
    sys.exit("неоднозначно — " + ", ".join(f"{k}: {tasks[k]['title']}" for k in hits))


def minutes(t):
    """Actual time spent, from the start/stop pairs in the log."""
    total = 0
    for r in t.get("runs") or []:
        try:
            a = datetime.fromisoformat(r["from"])
            b = datetime.fromisoformat(r["to"]) if r["to"] else datetime.now().astimezone()
            total += max(0, int((b - a).total_seconds() // 60))
        except Exception:
            continue
    return total


def fmt(t, tid):
    due = t.get("due")
    mark = ""
    if t.get("status") in ("done", "cancelled"):
        # for closed tasks the deadline is no longer news — show when it was done
        # the day the task was actually done, not when it got recorded
        closed = (t.get("due") or t.get("closed") or "")[:10]
        day = {date.today().isoformat(): "сьогодні",
               (date.today() - timedelta(days=1)).isoformat(): "вчора"}.get(closed, closed)
        proj = f" [{t['project']}]" if t.get("project") else ""
        return f"{tid}  {t['title']}{proj} · {day}"
    if t.get("period") and not due:
        kind, a, b = t["period"]
        a_, b_ = date.fromisoformat(a), date.fromisoformat(b)
        mark = (f" · {kind} {a_:%d.%m}" if a_ == b_ else f" · {kind} {a_:%d.%m}-{b_:%d.%m}")
        if b_ < date.today():                 # the window was missed, say so (t1324)
            mark += " ‼ прострочено"
    if due:
        d = date.fromisoformat(due)
        left = (d - date.today()).days
        mark = {0: " ⚠ сьогодні", 1: " · завтра"}.get(left, f" · {due}")
        if left < 0:
            mark = f" ‼ прострочено на {-left} дн"
    proj = f" [{t['project']}]" if t.get("project") else ""
    est = f" ~{t['estimate']}хв" if t.get("estimate") else ""
    blk = " 📌" if t.get("block") else ""      # 📌 = хоче блок часу
    spent = minutes(t)
    run = ""
    if t.get("running"):
        run = f" ▶ {spent} хв"
    elif spent:
        run = f" ⏱ {spent} хв"
    evs = [e for e in (t.get("events") or []) if e.get("kind", "plan") == "plan"]
    ev = ""
    if evs:
        nearest = min(e["start"] for e in evs)
        ev = f" 🗓 {nearest[8:10]}.{nearest[5:7]} {nearest[11:16]}" + (
            f" (+{len(evs) - 1})" if len(evs) > 1 else "")
    return f"{tid}  {t['title']}{proj}{mark}{est}{blk}{run}{ev}"


def write_view(tasks):
    openy = [(k, v) for k, v in tasks.items() if v["status"] == "open"]
    openy.sort(key=lambda kv: (kv[1].get("due") or "9999", kv[0]))
    lines = ["# Відкриті задачі", "",
             f"_оновлено {datetime.now():%Y-%m-%d %H:%M}, усього {len(openy)}_", ""]
    lines += [f"- `{k}` {fmt(v, '').strip()}" for k, v in openy] or ["- (порожньо)"]
    VIEW.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    cmd, rest = args[0], args[1:]
    _lock = writer_lock() if cmd in MUTATORS else None                   # noqa: F841
    tasks = state()

    if cmd == "add":
        flags = {}
        text_parts = []
        i = 0
        while i < len(rest):
            a = rest[i]
            if a == "--project" and i + 1 < len(rest):
                flags["project"] = rest[i + 1]; i += 2; continue
            if a == "--min" and i + 1 < len(rest):
                flags["estimate"] = int(rest[i + 1]); i += 2; continue
            if a == "--deep":
                flags["energy"] = "deep"; i += 1; continue
            if a == "--block":
                flags["block"] = True; i += 1; continue
            if a == "--period" and i + 1 < len(rest):
                flags["period_word"] = rest[i + 1]; i += 2; continue
            if a == "--source" and i + 1 < len(rest):
                flags["source"] = rest[i + 1]; i += 2; continue
            text_parts.append(a); i += 1
        raw = " ".join(text_parts)
        if flags.get("period_word"):
            raw = raw + " " + flags["period_word"]
        period, raw = parse_period(raw)
        due, title = parse_due(raw)
        tid = next_id(tasks)
        append({"op": "add", "id": tid, "title": title,
                "due": due.isoformat() if due else None,
                "period": ([period[0], period[1].isoformat(), period[2].isoformat()]
                           if period else None),
                "block": bool(flags.get("block")),
                "project": flags.get("project"), "estimate": flags.get("estimate"),
                "energy": flags.get("energy", "routine"),
                "source": flags.get("source", "telegram")})
        tasks = state(); write_view(tasks)
        print(fmt(tasks[tid], tid))

    elif cmd in ("done", "cancel"):
        tid = find(tasks, " ".join(rest))
        if tasks[tid].get("running"):      # closing also stops the clock
            append({"op": "stop", "id": tid})
        append({"op": cmd, "id": tid})
        tasks = state(); write_view(tasks)
        print(("закрито: " if cmd == "done" else "скасовано: ") + tasks[tid]["title"])

    elif cmd == "defer":
        tid = find(tasks, rest[0])
        phrase = " ".join(rest[1:])
        # the same two parsers add uses: «на вихідних» is a period, not a date (t1075)
        period, remainder = parse_period(phrase)
        due, _ = parse_due(remainder)
        if not due and not period:
            # writing due: null here silently wiped an existing deadline (t1048);
            # an empty phrase slipped past the guard and did the same (t1246)
            what = f"не зрозумів дату «{phrase}»" if phrase.strip() else "defer без дати"
            sys.exit(f"{what} — дедлайн лишається як був")
        rec = {"op": "defer", "id": tid, "due": due.isoformat() if due else None}
        if period:
            rec["period"] = [period[0], period[1].isoformat(), period[2].isoformat()]
        append(rec)
        tasks = state(); write_view(tasks)
        print(fmt(tasks[tid], tid))

    elif cmd == "edit":
        # a correction is a new event, never a rewrite of an old line
        tid = find(tasks, rest[0])
        rec = {"op": "edit", "id": tid}
        i = 1
        while i < len(rest):
            a = rest[i]
            if a == "--title" and i + 1 < len(rest):
                rec["title"] = rest[i + 1]; i += 2
            elif a == "--project" and i + 1 < len(rest):
                rec["project"] = rest[i + 1]; i += 2
            elif a == "--min" and i + 1 < len(rest):
                rec["estimate"] = int(rest[i + 1]); i += 2
            else:
                i += 1
        if len(rec) == 2:
            sys.exit("нічого не змінено: вкажи --title, --project або --min")
        append(rec)
        tasks = state(); write_view(tasks)
        print(fmt(tasks[tid], tid))

    elif cmd == "block":
        tid = find(tasks, rest[0])
        on = (rest[1:2] or ["on"])[0] not in ("off", "ні", "0")
        append({"op": "block", "id": tid, "block": on})
        tasks = state(); write_view(tasks)
        print(("у календар: " if on else "без календаря: ") + tasks[tid]["title"])

    elif cmd in ("start", "stop"):
        tid = find(tasks, " ".join(rest))
        append({"op": cmd, "id": tid})
        tasks = state(); write_view(tasks)
        t = tasks[tid]
        if cmd == "start":
            est = t.get("estimate")
            hint = f" Плановано {est} хв." if est else ""
            print(f"почав: {t['title']}.{hint}")
        else:
            spent, est = minutes(t), t.get("estimate")
            diff = ""
            if est:
                d = spent - est
                diff = f" — {'довше' if d > 0 else 'швидше'} за план на {abs(d)} хв" if abs(d) >= 5 else " — рівно за планом"
            print(f"зупинив: {t['title']}. Витрачено {spent} хв{diff}")

    elif cmd == "spent":
        rows = [(k, v) for k, v in tasks.items() if minutes(v)]
        if rest:
            rows = [(k, v) for k, v in rows if k == find(tasks, " ".join(rest))]
        if not rows:
            print("факту ще немає — користуйся start/stop")
        for k, v in sorted(rows, key=lambda kv: -minutes(kv[1])):
            est = v.get("estimate")
            plan = f"план {est}" if est else "без плану"
            print(f"{k}  {v['title'][:46]:48} {plan:>10} | факт {minutes(v)} хв")

    elif cmd == "similar":
        """What comparable work actually took — the basis for the next estimate."""
        needle = set(w.lower() for w in " ".join(rest).split() if len(w) > 3)
        scored = []
        for k, v in tasks.items():
            spent = minutes(v)
            if not spent:
                continue
            words = set(w.lower() for w in v["title"].split() if len(w) > 3)
            overlap = len(needle & words)
            if overlap or (v.get("project") and v["project"] in " ".join(rest).lower()):
                scored.append((overlap, spent, k, v))
        if not scored:
            print("схожого з виміряним часом ще немає")
        for _, spent, k, v in sorted(scored, key=lambda x: (-x[0], -x[1]))[:5]:
            est = v.get("estimate") or 0
            print(f"{k}  {v['title'][:44]:46} план {est or '—':>4} | факт {spent} хв")

    elif cmd == "link":
        tid = find(tasks, rest[0])
        append({"op": "link", "id": tid, "event": rest[1],
                "start": rest[2], "end": rest[3],
                "calendar": rest[4] if len(rest) > 4 else "noos",
                "kind": rest[5] if len(rest) > 5 else "plan"})
        tasks = state(); write_view(tasks)
        print(fmt(tasks[tid], tid))

    elif cmd == "unlink":
        tid = find(tasks, rest[0])
        append({"op": "unlink", "id": tid, "event": rest[1]})
        tasks = state(); write_view(tasks)
        print(fmt(tasks[tid], tid))

    elif cmd == "events":
        sel = [find(tasks, rest[0])] if rest else [k for k, v in tasks.items()
                                                   if v.get("events") and v["status"] == "open"]
        if not sel:
            print("подій немає")
        for tid in sel:
            t = tasks[tid]
            print(f"{tid}  {t['title']}")
            for e in t.get("events", []):
                mark = "🗓" if e.get("kind", "plan") == "plan" else "✔"
                print(f"    {mark} {e['start']} → {e['end']}"
                      f"  [{e.get('calendar', 'noos')}]  {e['event']}")

    elif cmd == "list":
        show_all = "--all" in rest
        rows = [(k, v) for k, v in tasks.items() if show_all or v["status"] == "open"]
        rows.sort(key=lambda kv: (kv[1].get("due") or "9999", kv[0]))
        if not rows:
            print("задач немає")
        for k, v in rows:
            flag = {"open": "", "done": " ✓", "cancelled": " ✗"}[v["status"]]
            print(fmt(v, k) + flag)

    elif cmd == "md":
        write_view(tasks); print(VIEW)

    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
