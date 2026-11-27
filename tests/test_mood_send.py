"""t1172 — a failed Telegram delivery of the morning reading must be detected.

notify.sh's exit code is the delivery verdict (t1121); mood.send() used to drop it, so the
08:15 reading could silently never arrive while the timer showed success and report_failure
(t1160) was never invoked.
"""
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "status"))
import mood
import mood2


def fake_run(returncode):
    def run(cmd, **kw):
        return types.SimpleNamespace(returncode=returncode, args=cmd)
    return run


def test_send_returns_false_when_notify_fails(monkeypatch):
    """TC1: a non-zero notify.sh exit is a failed delivery."""
    monkeypatch.setattr(mood.subprocess, "run", fake_run(1))
    assert mood.send("текст", voice="голос") is False


def test_send_returns_true_when_both_calls_land(monkeypatch):
    """TC1: both calls at 0 — delivered."""
    monkeypatch.setattr(mood.subprocess, "run", fake_run(0))
    assert mood.send("текст", voice="голос") is True


def test_mood2_send_raises_undelivered(monkeypatch):
    """TC2: v2's sender must not swallow a failed delivery."""
    monkeypatch.setattr(mood2, "placeholders", lambda: [])
    monkeypatch.setattr(mood2.mood, "send", lambda *a, **k: False)
    with pytest.raises(mood2.Undelivered):
        mood2.send("ДЕНЬ\nтекст читання")


def test_mood2_main_reports_a_failed_delivery(monkeypatch):
    """TC3: --send with a dead Telegram returns non-zero and says so in the chat."""
    reported = []
    monkeypatch.setattr(mood2, "require_config", lambda: None)
    monkeypatch.setattr(mood2, "stages", lambda: ["письмо"])
    monkeypatch.setattr(mood2, "run", lambda day, dry_run, note: {"письмо": "читання"})
    monkeypatch.setattr(mood2, "send",
                        lambda text: (_ for _ in ()).throw(mood2.Undelivered("нотіфай впав")))
    monkeypatch.setattr(mood2, "report_failure", lambda text: reported.append(text))
    monkeypatch.setattr(sys, "argv", ["mood2.py", "--send", "--day", "2026-11-13"])
    rc = mood2.main()
    assert rc != 0
    assert reported and "не надіслал" in reported[0]


# --- t1204: mood.json is written atomically, like every other state file ---------------

def test_state_writes_are_atomic(monkeypatch, tmp_path):
    """t1204: save_state and save_bio_state used a bare write_text (truncate, then write);
    a kill mid-write left torn JSON that zirka_context choked on. Both must go through
    atomic_write_text, and still produce the same valid state."""
    import json as _json
    from datetime import date as _date
    calls = []
    monkeypatch.setattr(mood, "state_path", lambda key: tmp_path / "mood.json")
    monkeypatch.setattr(mood, "atomic_write_text",
                        lambda p, s, **kw: calls.append((p, s)))
    mood.save_state(_date(2026, 11, 18), {"conclusion": "ок"},
                    {"day": "день", "claim_list": []}, "Ф+1")
    mood.save_bio_state(_date(2026, 11, 18), {"conclusion": "ок"}, "Ф+1")
    assert len(calls) == 2
    for p, s in calls:
        assert _json.loads(s)["day"] == "2026-11-18"


# --- t1211: a failed 08:20 biorhythms run must say so in the chat ----------------------

def _bio_argv(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["mood.py", "--only", "bio", "--day", "2026-11-19"])
    monkeypatch.setattr(mood.astro, "birth_data",
                        lambda: types.SimpleNamespace(date="1980-01-01"))
    monkeypatch.setattr(mood.astro, "biorhythms", lambda *a, **k: {})
    monkeypatch.setattr(mood.astro, "format_biorhythms", lambda *a, **k: {})
    monkeypatch.setattr(mood.astro, "facts", lambda day: [])


def test_bio_failure_is_reported_in_the_chat(monkeypatch):
    """t1211 TC1: a RuntimeError from the model call becomes a notice, not silence."""
    reported = []
    _bio_argv(monkeypatch)
    monkeypatch.setattr(mood, "write_biorhythms",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("login expired")))
    monkeypatch.setattr(mood, "report_failure", lambda text: reported.append(text))
    rc = mood.main()
    assert rc != 0
    assert reported and "іоритми" in reported[0]


def test_bio_failure_propagates_under_dry_run(monkeypatch):
    """t1211 TC2: --dry-run wants the traceback, not a Telegram message."""
    _bio_argv(monkeypatch)
    monkeypatch.setattr(sys, "argv",
                        ["mood.py", "--only", "bio", "--day", "2026-11-19", "--dry-run"])
    monkeypatch.setattr(mood, "write_biorhythms",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        mood.main()


# --- t1274: the tail of the bio morning (log, save, send) gets the same net -------------

_BIO = {"figures": "Ф+1", "conclusion": "ок", "raw": "Ф+1\nок"}


def test_bio_undelivered_send_is_reported(monkeypatch):
    """t1274 TC1: notify.sh failing on both legs made send() return False — exit 2 with one
    stderr line, no chat report, while save_bio_state already marked the morning fresh."""
    reported = []
    _bio_argv(monkeypatch)
    monkeypatch.setattr(mood, "write_biorhythms", lambda *a, **k: dict(_BIO))
    monkeypatch.setattr(mood, "log_run", lambda *a, **k: None)
    monkeypatch.setattr(mood, "save_bio_state", lambda *a, **k: None)
    monkeypatch.setattr(mood, "send", lambda *a, **k: False)
    monkeypatch.setattr(mood, "report_failure", lambda text: reported.append(text))
    rc = mood.main()
    assert rc != 0
    assert reported and "іоритми" in reported[0]


def test_bio_state_write_failure_is_reported_not_a_traceback(monkeypatch):
    """t1274 TC2: an OSError from save_bio_state (disk full) died as a raw traceback —
    the unit went red and the chat stayed silent."""
    reported = []
    _bio_argv(monkeypatch)
    monkeypatch.setattr(mood, "write_biorhythms", lambda *a, **k: dict(_BIO))
    monkeypatch.setattr(mood, "log_run", lambda *a, **k: None)
    monkeypatch.setattr(mood, "save_bio_state",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("диск повний")))
    monkeypatch.setattr(mood, "send", lambda *a, **k: True)
    monkeypatch.setattr(mood, "report_failure", lambda text: reported.append(text))
    rc = mood.main()
    assert rc != 0
    assert reported


def test_bio_dry_run_touches_nothing(monkeypatch, capsys):
    """t1274 TC3: --dry-run prints and exits 0 without log, state, or notify."""
    _bio_argv(monkeypatch)
    monkeypatch.setattr(sys, "argv",
                        ["mood.py", "--only", "bio", "--day", "2026-11-19", "--dry-run"])
    monkeypatch.setattr(mood, "write_biorhythms", lambda *a, **k: dict(_BIO))
    for name in ("log_run", "save_bio_state", "send"):
        monkeypatch.setattr(mood, name,
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert mood.main() == 0
    assert "Біоритми" in capsys.readouterr().out


def test_report_failure_never_raises(monkeypatch):
    """t1211 TC3: a broken notify must not mask the real exit code."""
    def boom(*a, **k):
        raise OSError("notify зламався")
    monkeypatch.setattr(mood.subprocess, "run", boom)
    mood.report_failure("текст")  # must not raise
