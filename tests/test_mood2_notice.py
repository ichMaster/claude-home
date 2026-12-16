"""t1360 — a failure notice goes out once a day, not on every run that hits it.

The nightly review exercises `mood2.py --send` several times a morning; each run hit the same
refusal and each one spoke, so one line arrived four to eight times.
"""
import importlib.util
import subprocess
import sys
import types
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "status"))

spec = importlib.util.spec_from_file_location("mood2", ROOT / "status" / "mood2.py")
mood2 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mood2)


def harness(monkeypatch, tmp_path, today=date(2026, 12, 15), rc=0):
    """Capture what would be sent, with the memo in a temporary file. notify.sh's exit code
    is the delivery verdict (t1128), so the stub reports one — rc — like the real thing."""
    sent = []

    def run(*a, **k):
        sent.append(a[0][-1])
        return types.SimpleNamespace(returncode=rc)

    monkeypatch.setattr(mood2.subprocess, "run", run)
    monkeypatch.setattr(mood2, "NOTICE_MEMO", tmp_path / "mood2-notices.json")
    monkeypatch.setattr(mood2, "notice_day", lambda: today)
    return sent


def test_the_same_notice_twice_in_a_day_is_sent_once(monkeypatch, tmp_path):
    """TC1 regression."""
    sent = harness(monkeypatch, tmp_path)
    mood2.report_failure("Ранкове читання не запустилось: ще заготовки")
    mood2.report_failure("Ранкове читання не запустилось: ще заготовки")
    assert len(sent) == 1


def test_a_different_notice_the_same_day_is_sent(monkeypatch, tmp_path):
    """TC2: a new problem is news."""
    sent = harness(monkeypatch, tmp_path)
    mood2.report_failure("Ранкове читання не запустилось: ще заготовки")
    mood2.report_failure("Ранкового читання сьогодні немає: календаря немає")
    assert len(sent) == 2


def test_the_same_notice_tomorrow_is_sent_again(monkeypatch, tmp_path):
    """TC3: the memo is per day — a failure that lasts is reported each morning."""
    sent = harness(monkeypatch, tmp_path, date(2026, 12, 15))
    mood2.report_failure("Ранкове читання не запустилось: ще заготовки")
    monkeypatch.setattr(mood2, "notice_day", lambda: date(2026, 12, 16))
    mood2.report_failure("Ранкове читання не запустилось: ще заготовки")
    assert len(sent) == 2


def test_a_broken_memo_does_not_silence_and_does_not_raise(monkeypatch, tmp_path):
    """TC4 edge: a lost memory costs a duplicate, never a silence."""
    memo = tmp_path / "mood2-notices.json"
    memo.write_text("{ torn", encoding="utf-8")
    sent = harness(monkeypatch, tmp_path)
    mood2.report_failure("Ранкове читання не запустилось: ще заготовки")
    assert len(sent) == 1


# --- t1368: only a DELIVERED notice is remembered ---------------------------------------------
# notify.sh's exit code is the delivery verdict (t1128). A failed delivery used to be
# recorded all the same, and notice_seen then silenced the identical real notice for the
# rest of the day — the silent morning this net exists to prevent.

def test_a_failed_delivery_is_not_remembered(monkeypatch, tmp_path):
    """TC1 regression: notify.sh exits 1 → the next identical notice still goes out."""
    sent = harness(monkeypatch, tmp_path, rc=1)
    mood2.report_failure("Ранкового читання сьогодні немає: календаря немає")
    mood2.report_failure("Ранкового читання сьогодні немає: календаря немає")
    assert len(sent) == 2


def test_a_raised_delivery_is_not_remembered(monkeypatch, tmp_path):
    """TC2: a timeout is an undelivered notice, not a delivered one."""
    sent = harness(monkeypatch, tmp_path)
    calls = []

    def boom(*a, **k):
        calls.append(a[0][-1])
        raise subprocess.TimeoutExpired(cmd="notify.sh", timeout=120)

    monkeypatch.setattr(mood2.subprocess, "run", boom)
    mood2.report_failure("Ранкового читання сьогодні немає: календаря немає")
    monkeypatch.setattr(mood2.subprocess, "run",
                        lambda *a, **k: (sent.append(a[0][-1]),
                                         types.SimpleNamespace(returncode=0))[1])
    mood2.report_failure("Ранкового читання сьогодні немає: календаря немає")
    assert len(calls) == 1 and len(sent) == 1


def test_an_unwritable_memo_still_sends(monkeypatch, tmp_path):
    """TC4 edge: the net must survive a read-only state directory."""
    sent = harness(monkeypatch, tmp_path)
    monkeypatch.setattr(mood2, "NOTICE_MEMO", tmp_path / "nope" / "deep" / "memo.json")
    monkeypatch.setattr(mood2.Path, "write_text",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("read-only")))
    mood2.report_failure("Ранкове читання не запустилось: ще заготовки")
    assert len(sent) == 1
