#!/usr/bin/env python
"""Watcher: checks the probes every 15 minutes and speaks only when there is
something to say — a change or a problem.

Rules:
  alert  — sent on every change; if it persists, repeated once every 3 hours
  warn   — sent only when the signature changes (a new outage schedule, say)
  info   — silent; reaches the user only through the full digest
  news   — only topics marked "терміново": true

The signature is what counts as "the same news". If it has not changed, the user is
not disturbed again.
"""
import datetime
import json, os, signal, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from noosconf import atomic_write_text, conf, path

HOME = path("paths.home")
STATE = HOME / "status" / "state" / "watch.json"
# `auth` (t1187): a lost Claude login is otherwise silent — the session is alive and mute
DEFAULT_PROBES = ["alarm", "loe", "host", "services", "auth"]


def probe_list(argv, configured):
    """Which probes this run watches: the command line, then `watch.probes`, then the
    default (t1259). A non-list or empty configured value falls back to the default — an
    empty list would make run.sh return nothing, which this script reads as a dead run."""
    named = [str(x).strip() for x in argv if str(x).strip()]
    if named:
        return named
    if isinstance(configured, list):
        names = [str(x).strip() for x in configured if str(x).strip()]
        if names:
            return names
    return list(DEFAULT_PROBES)


PROBES = probe_list(sys.argv[1:], conf("watch.probes", None))
REMIND_AFTER = conf("watch.remind_after_sec", 3 * 3600)  # reminder for a lasting alert
PROBE_TIMEOUT = conf("watch.probe_timeout_sec", 300)     # a wedged probe must not hang the run
NOTIFY_TIMEOUT = conf("watch.notify_timeout_sec", 180)


def run_bounded(cmd, timeout):
    """(returncode, stdout) — or None when the command did not finish in time.

    The whole process group dies on timeout (t1201): killing the shell alone leaves a
    wedged grandchild (docker ps, tmux) holding the inherited stdout pipe, and the
    follow-up communicate() would block on it forever — which is exactly how one stuck
    daemon used to stop all alerting until someone killed the oneshot by hand."""
    proc = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=timeout)
        return proc.returncode, out
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        return None

def loe_lead(v, now):
    """The start of the latest window whose `watch.loe_lead_min` lead has begun, or "".

    This is the whole heads-up rule: a quarter of an hour before an outage the signature
    moves once, so one message goes out. The marker is sticky — it holds through the window
    and after it, until the next window's lead — because it used to clear at the window
    start, and that second move re-announced the outage it had just announced (t1366).
    """
    lead = conf("watch.loe_lead_min", 15) * 60
    day = datetime.date.fromtimestamp(now)
    best, got = None, ""
    for pair in v.get("intervals") or []:
        try:
            h, m = (int(x) for x in str(pair[0]).split(":"))
            start = datetime.datetime.combine(
                day, datetime.time(h % 24, m)).timestamp() + (86400 if h >= 24 else 0)
        except (TypeError, ValueError, IndexError):
            continue          # a malformed interval is not worth killing the run over
        if start - now <= lead and (best is None or start > best):
            best, got = start, str(pair[0])
    return got


def signature(p, now=None, prev_sig=None):
    """What counts as a change — one rule per probe."""
    v = p.get("value") or {}
    pid = p.get("id", "")
    now = time.time() if now is None else now
    if pid == "loe":
        if not p.get("ok", True):
            # a failed fetch is its own news, said once. The last good schedule rides
            # along inside the signature, so recovery to an unchanged schedule stays
            # silent and a schedule changed during the API outage still speaks (t1372)
            carried = {}
            try:
                parsed = json.loads(prev_sig or "")
                if isinstance(parsed, dict):
                    carried = parsed
            except (TypeError, ValueError):
                pass
            days = carried.get("days") if isinstance(carried.get("days"), dict) else {}
            return json.dumps({"days": days, "day": str(carried.get("day") or ""),
                               "lead": str(carried.get("lead") or ""),
                               "fail": p.get("text", "")[:120]},
                              ensure_ascii=False, sort_keys=True)
        # the operator's «станом на …» stamp moves several times a day over an unchanged
        # schedule, and every move used to re-announce the same outage (t1359). The entries
        # are keyed by date so that midnight — tomorrow becoming today (t1291) — moves no
        # key, and loe_changed() can tell rotation from news (t1367)
        day = str(v.get("day") or "")
        days = {}
        if v.get("schedule"):
            days[day] = v.get("schedule")
        tom = v.get("tomorrow") or {}
        if isinstance(tom, dict) and tom.get("schedule"):
            days[str(tom.get("day") or "+1")] = tom.get("schedule")
        return json.dumps({"days": days, "day": day, "lead": loe_lead(v, now)},
                          ensure_ascii=False, sort_keys=True)
    if pid == "alarm":
        # the level too: a yellow→red escalation used to read as "no change" and stay
        # silent until the 3-hour reminder (t1222)
        return f"{v.get('district_alert')}|{v.get('region_alert')}|{v.get('level')}"
    if pid == "host":
        # do not twitch on every percent, only on tens
        return f"{(v.get('disk_used_pct') or 0)//10}|{p.get('severity')}"
    if pid == "services":
        # docker too: without it the t1208 «docker не відповідає» warn was byte-identical
        # to the healthy state and could never fire (t1236)
        return json.dumps({k: v.get(k) for k in ("tmux", "claude_home", "memory_timer",
                                                 "exited", "docker")},
                          ensure_ascii=False)
    if pid.startswith("news:"):
        return str(len((v.get("items") or [])))
    return p.get("text", "")[:120]

def loe_changed(prev_sig, sig):
    """Whether the movement of the loe signature is news (t1367).

    At midnight the probe serves tomorrow's windows as today's (t1291) and yesterday's
    entry leaves the mapping — the same facts, re-announced at 00:05 every night the next
    day had windows. A past date leaving is not news. News is: a new or changed date entry,
    a heads-up beginning (the new lead marker non-empty and moved), a current or future
    date's windows being withdrawn (the ✅ recovery, or tomorrow cancelled — t1373), or the
    schedule becoming unavailable (the fail marker, said once — t1372).
    """
    if prev_sig == sig:
        return False
    try:
        old, new = json.loads(prev_sig), json.loads(sig)
    except (TypeError, ValueError):
        return True            # a pre-t1367 flat signature: compared the old way, once
    if not isinstance(old, dict) or not isinstance(new, dict):
        return True
    if new.get("fail"):
        # unavailability of the schedule is said once; a lasting (or re-worded) API
        # outage is the same news (t1372)
        return not old.get("fail")
    old_days = old.get("days") if isinstance(old.get("days"), dict) else {}
    new_days = new.get("days") if isinstance(new.get("days"), dict) else {}
    lead = str(new.get("lead") or "")
    if lead and lead != str(old.get("lead") or ""):
        return True
    if any(old_days.get(d) != s for d, s in new_days.items()):
        return True
    # a date leaving the mapping is rotation only when it is already past: at midnight the
    # leaving key is yesterday. Today's windows withdrawn (the ✅ recovery) or tomorrow's
    # cancelled (t1373) both leave a key that is not before the current day — that is news
    cur = str(new.get("day") or "")
    return any(d not in new_days and d >= cur for d in old_days)


def load_state():
    """Torn state (kill mid-write) must not stop the watcher forever — alerts matter more
    than one run's dedup memory (t1046)."""
    try:
        return json.loads(STATE.read_text()) if STATE.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(st):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(STATE, json.dumps(st, ensure_ascii=False, indent=1))


def main():
    res = run_bounded([HOME / "status" / "run.sh", *PROBES], PROBE_TIMEOUT)
    if res is None:
        print(f"run.sh не відповів за {PROBE_TIMEOUT} с — стан не чіпаю")
        return
    raw = res[1]
    try:
        probes = json.loads(raw) if raw.strip() else []
    except json.JSONDecodeError:
        probes = []
    # run.sh always emits one entry per probe, so an empty list means it died — saving the
    # empty newstate would wipe every signature and re-send every active warn (t1168)
    if not probes:
        print("run.sh нічого не повернув — стан не чіпаю")
        return

    state = load_state()
    now = time.time()
    send, newstate = [], {}

    for p in probes:
        pid = p.get("id", "?")
        sev = p.get("severity", "info")
        prev = state.get(pid, {})
        # loe needs the stored signature: a failed fetch carries the last good schedule
        # forward so recovery can be compared against it (t1372)
        sig = signature(p, now, prev.get("sig"))

        changed = (loe_changed(prev.get("sig"), sig) if pid == "loe"
                   else prev.get("sig") != sig)
        stale = now - prev.get("sent", 0) > REMIND_AFTER

        if sev == "alert" and (changed or stale):
            send.append(("🔴", p))
        elif sev == "warn" and changed:
            send.append(("🟡", p))
        elif sev == "info" and changed and prev.get("sev") in ("warn", "alert"):
            send.append(("✅", p))            # повернулось у норму — теж новина

        newstate[pid] = {"sig": sig, "sev": sev,
                         "sent": now if any(x[1] is p for x in send) else prev.get("sent", 0)}

    # a probe absent from this run (argv subset, or dropped by a torn run.sh cache) keeps
    # its old entry — replacing the file wholesale re-fired every warn next tick (t1334)
    newstate = {**state, **newstate}

    if not send:
        save_state(newstate)
        print("тихо")
        return

    body = "\n".join(f"{mark} {p.get('text','')}" for mark, p in send)
    voice = any(p.get("severity") == "alert" for _, p in send)
    # a probe may carry a `voice` copy without Latin script, which the synthesizer mangles
    # (t1187: the login fix names ssh, tmux and /login)
    spoken = "\n".join(p.get("voice") or p.get("text", "") for _, p in send)
    cmd = [str(HOME / "notify.sh")] + (["--voice"] if voice else [])
    if any(p.get("voice") for _, p in send):
        cmd += ["--voice-text", spoken]
    cmd.append(body)
    # state is persisted only after a delivered send: warn fires on signature change alone,
    # so recording an undelivered one would silence that alert forever (t1046)
    sent_res = run_bounded(cmd, NOTIFY_TIMEOUT)
    if sent_res is not None and sent_res[0] == 0:
        save_state(newstate)
    else:
        print("notify.sh не вдався — стан не записую, повторю наступного разу")
    print(body)


if __name__ == "__main__":
    main()
