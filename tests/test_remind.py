"""t1050 — a reminders.json torn by a crash mid-write must not stop the nudge timer
forever: the state read falls back to {} and the run leaves valid state behind."""
import importlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "status"))

remind = importlib.import_module("remind")


def test_corrupt_state_does_not_stop_reminders(monkeypatch, tmp_path):
    """TC1: truncated state → the run completes and rewrites valid JSON."""
    st = tmp_path / "reminders.json"
    st.write_text('{"ev1:lead": "2026-10-')
    monkeypatch.setattr(remind, "STATE", st)
    monkeypatch.setattr(remind, "asleep", lambda now: False)
    monkeypatch.setattr(remind, "task_state", lambda: {})
    remind.main()
    assert json.loads(st.read_text()) == {}


def test_recorded_nudge_not_resent(monkeypatch, tmp_path):
    """TC2: a lead nudge already in state is not sent again."""
    now = datetime.now()
    start = (now + timedelta(minutes=remind.LEAD)).isoformat(timespec="seconds")
    st = tmp_path / "reminders.json"
    st.write_text(json.dumps({remind.nudge_key("ev1", start, "lead"):
                              now.isoformat(timespec="seconds")}))
    monkeypatch.setattr(remind, "STATE", st)
    monkeypatch.setattr(remind, "asleep", lambda now: False)
    monkeypatch.setattr(remind, "task_state", lambda: {
        "t1": {"status": "open", "title": "тест",
               "events": [{"event": "ev1", "start": start, "end": ""}]}})
    sent = []
    monkeypatch.setattr(remind, "notify", sent.append)
    remind.main()
    assert sent == []


# --- t1167: a nudge is recorded as sent only when notify.sh actually delivered it -------

def _event_in_lead_window(now):
    start = (now + timedelta(minutes=remind.LEAD)).isoformat(timespec="seconds")
    return {"t1": {"status": "open", "title": "тест",
                   "events": [{"event": "ev1", "start": start, "end": ""}]}}


def _run_with_notify_rc(monkeypatch, tmp_path, rc):
    import types
    st = tmp_path / "reminders.json"
    monkeypatch.setattr(remind, "STATE", st)
    monkeypatch.setattr(remind, "asleep", lambda now: False)
    monkeypatch.setattr(remind, "task_state",
                        lambda: _event_in_lead_window(datetime.now()))
    monkeypatch.setattr(remind.subprocess, "run",
                        lambda *a, **kw: types.SimpleNamespace(returncode=rc,
                                                               stdout="", stderr=""))
    remind.main()
    return json.loads(st.read_text()) if st.exists() else {}


def test_failed_send_is_not_recorded(monkeypatch, tmp_path):
    """TC1 (t1167): notify.sh exits 1 → the key must not be recorded, so the next tick
    retries inside the window instead of losing the nudge forever."""
    saved = _run_with_notify_rc(monkeypatch, tmp_path, 1)
    assert not [k for k in saved if k.startswith("ev1:") and k.endswith(":lead")]


def test_delivered_send_is_recorded(monkeypatch, tmp_path):
    """TC2 (t1167): notify.sh exits 0 → recorded, so it is not sent twice."""
    saved = _run_with_notify_rc(monkeypatch, tmp_path, 0)
    assert [k for k in saved if k.startswith("ev1:") and k.endswith(":lead")]


# --- t1205: a rebooked block (same event id, new start) must nudge again ---------------

def test_rebooked_block_nudges_again(monkeypatch, tmp_path):
    """TC1 (t1205): the replan flow moves a block via update_event — the Google event keeps
    its id — and the id-only key silently swallowed the new time's nudges. The key is
    scoped to the start now, so the moved block gets its heads-up."""
    now = datetime.now()
    old_start = (now - timedelta(hours=6)).isoformat(timespec="seconds")
    new_start = (now + timedelta(minutes=remind.LEAD)).isoformat(timespec="seconds")
    st = tmp_path / "reminders.json"
    st.write_text(json.dumps({
        remind.nudge_key("ev1", old_start, "lead"): now.isoformat(timespec="seconds"),
        remind.nudge_key("ev1", old_start, "checkin"): now.isoformat(timespec="seconds")}))
    monkeypatch.setattr(remind, "STATE", st)
    monkeypatch.setattr(remind, "asleep", lambda now: False)
    monkeypatch.setattr(remind, "task_state", lambda: {
        "t1": {"status": "open", "title": "тест",
               "events": [{"event": "ev1", "start": new_start, "end": ""}]}})
    sent = []
    monkeypatch.setattr(remind, "notify", lambda text: sent.append(text) or True)
    remind.main()
    assert len(sent) == 1, "the moved block got no heads-up"


# --- t1266: an aware start is converted to local time, not stripped of its offset --------

def _run_capturing(monkeypatch, tmp_path, start_raw):
    st = tmp_path / "reminders.json"
    monkeypatch.setattr(remind, "STATE", st)
    monkeypatch.setattr(remind, "asleep", lambda now: False)
    monkeypatch.setattr(remind, "task_state", lambda: {
        "t1": {"status": "open", "title": "тест",
               "events": [{"event": "ev1", "start": start_raw, "end": ""}]}})
    sent = []
    monkeypatch.setattr(remind, "notify", lambda msg: sent.append(msg) or True)
    remind.main()
    return sent


def test_utc_offset_start_nudges_at_the_local_time(monkeypatch, tmp_path):
    """t1266 TC1 — a +00:00 start is a moment, not a wall clock: the lead nudge fires
    when the LOCAL time is LEAD minutes before it, and the text shows local time."""
    from datetime import timezone
    local = (datetime.now() + timedelta(minutes=remind.LEAD)).replace(microsecond=0)
    start_raw = local.astimezone().astimezone(timezone.utc).isoformat(timespec="seconds")
    sent = _run_capturing(monkeypatch, tmp_path, start_raw)
    assert sent, "the lead nudge did not fire for a UTC-form start in the window"
    assert f"{local:%H:%M}" in sent[0]


def test_z_suffix_start_is_not_silently_skipped(monkeypatch, tmp_path):
    """t1266 TC2 — the 'Z' form must not fall into the ValueError-skip on Python 3.10."""
    from datetime import timezone
    local = (datetime.now() + timedelta(minutes=remind.LEAD)).replace(microsecond=0)
    start_raw = (local.astimezone().astimezone(timezone.utc)
                 .strftime("%Y-%m-%dT%H:%M:%SZ"))
    sent = _run_capturing(monkeypatch, tmp_path, start_raw)
    assert sent, "a Z-suffix start got no nudge at all"


# --- t1280: the sleep window is read from the keys the config actually defines ----------

def test_sleep_window_reads_committed_keys(monkeypatch):
    """t1280 TC1 — config.json defines tasks.sleep.from/to; the module used to read
    tasks.sleep.від/до, which exist nowhere, so a configured window was silently ignored
    and the hardcoded 00:00–08:00 was always in force."""
    import noosconf
    real_conf = noosconf.conf

    def fake_conf(dotted, default=None):
        if dotted == "tasks.sleep.from":
            return "01:00"
        if dotted == "tasks.sleep.to":
            return "05:00"
        return real_conf(dotted, default)

    monkeypatch.setattr(noosconf, "conf", fake_conf)
    try:
        mod = importlib.reload(remind)
        assert (mod.SLEEP_FROM, mod.SLEEP_TO) == ("01:00", "05:00"), \
            "the configured sleep window was ignored"
        assert mod.asleep(datetime(2026, 11, 29, 3, 0))
        assert not mod.asleep(datetime(2026, 11, 29, 7, 0))
    finally:
        monkeypatch.undo()
        importlib.reload(remind)


# --- t1323: a fact-kind mirror (the «✔» event spanning the real run) is history, not a -------
# plan — nudging about it asks «Усе за планом?» for work already reported finished, and
# doubles the check-in when the run matched a planned block.

def _task_with_event(now, kind=None, event="ev1"):
    start = (now - timedelta(minutes=remind.CHECKIN + 1)).isoformat(timespec="seconds")
    e = {"event": event, "start": start, "end": ""}
    if kind is not None:
        e["kind"] = kind
    return {"t1": {"status": "open", "title": "акваріум", "events": [e]}}


def _nudges_sent(monkeypatch, tmp_path, tasks):
    st = tmp_path / "reminders.json"
    monkeypatch.setattr(remind, "STATE", st)
    monkeypatch.setattr(remind, "asleep", lambda now: False)
    monkeypatch.setattr(remind, "task_state", lambda: tasks)
    sent = []
    monkeypatch.setattr(remind, "notify", lambda msg: sent.append(msg) or True)
    remind.main()
    return sent


def test_a_fact_mirror_gets_no_checkin(monkeypatch, tmp_path):
    """t1323 TC1: kind=fact in the check-in window → silence."""
    sent = _nudges_sent(monkeypatch, tmp_path, _task_with_event(datetime.now(), kind="fact"))
    assert sent == []


def test_a_plan_event_still_gets_its_checkin(monkeypatch, tmp_path):
    """t1323 TC2: the same window with kind=plan keeps nudging."""
    sent = _nudges_sent(monkeypatch, tmp_path, _task_with_event(datetime.now(), kind="plan"))
    assert len(sent) == 1 and "за планом" in sent[0]


def test_a_kindless_event_is_treated_as_plan(monkeypatch, tmp_path):
    """t1323 TC3: pre-kind log lines default to plan, matching store.py's replay."""
    sent = _nudges_sent(monkeypatch, tmp_path, _task_with_event(datetime.now(), kind=None))
    assert len(sent) == 1
