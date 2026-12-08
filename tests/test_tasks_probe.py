"""t1324 — a period task whose window has fully passed must escalate like an overdue
dated task, not sit under «на період» at severity info forever."""
import importlib
import json
import runpy
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tasks"))

store = importlib.import_module("store")

PROBE = str(ROOT / "status" / "probes" / "tasks.py")


def _probe(monkeypatch, capsys, tasks):
    monkeypatch.setattr(store, "state", lambda: tasks)
    runpy.run_path(PROBE)
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _period_task(start, end):
    return {"t9": {"status": "open", "title": "перебрати акваріум",
                   "period": ["вихідні", start.isoformat(), end.isoformat()]}}


def test_an_expired_period_goes_overdue_and_warn(monkeypatch, capsys):
    """TC1: the window ended yesterday → прострочено, warn, not «на період»."""
    today = date.today()
    out = _probe(monkeypatch, capsys,
                 _period_task(today - timedelta(days=2), today - timedelta(days=1)))
    assert out["severity"] == "warn"
    assert out["value"]["overdue"] == 1
    assert out["value"]["periods"] == 0


def test_a_current_period_stays_info(monkeypatch, capsys):
    """TC2: the window contains today → «на період», info, as before."""
    today = date.today()
    out = _probe(monkeypatch, capsys,
                 _period_task(today, today + timedelta(days=1)))
    assert out["severity"] == "info"
    assert out["value"]["overdue"] == 0
    assert out["value"]["periods"] == 1


def test_fmt_marks_an_expired_period(monkeypatch):
    """TC3: the list line says the window was missed; a current one stays quiet."""
    today = date.today()
    stale = {"status": "open", "title": "перебрати акваріум",
             "period": ["вихідні", (today - timedelta(days=2)).isoformat(),
                        (today - timedelta(days=1)).isoformat()]}
    fresh = {"status": "open", "title": "перебрати акваріум",
             "period": ["вихідні", today.isoformat(),
                        (today + timedelta(days=1)).isoformat()]}
    assert "прострочено" in store.fmt(stale, "t9")
    assert "прострочено" not in store.fmt(fresh, "t9")
