"""t1061 — the horoscope and the biorhythms are two readings and must stay two.

Everything else in the design keeps them apart: two model calls, two messages, two voices,
and a biorhythm prompt forbidden to name a planet. The probe was the one place that glued
them back together, appending the three figures to the astrology summary.

The probes are scripts that run on import, so they are executed with `runpy` while
`noosconf.path` points at a temporary state file — no config file is touched.
"""
import io
import json
import runpy
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import noosconf

ROOT = Path(__file__).resolve().parents[1]
PROBES = ROOT / "status" / "probes"

TODAY = datetime.now(ZoneInfo("Europe/Kyiv")).date().isoformat()
STATE = {
    "day": TODAY,
    "biorhythms": "фізичний -0.63 (спадає) · емоційний -1.00 (низький)",
    "bio_conclusion": "Тіло просить спокою.",
    "summary": "Тон ставить Плутон. Місяць у Раку дає відновлення.",
}


def run(probe: str, state: dict, tmp_path: Path, monkeypatch) -> dict:
    f = tmp_path / "mood.json"
    f.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(noosconf, "path", lambda *a, **k: f)
    buf = io.StringIO()
    with redirect_stdout(buf):
        runpy.run_path(str(PROBES / f"{probe}.py"), run_name="probe")
    return json.loads(buf.getvalue())


def test_mood_probe_carries_no_biorhythms(tmp_path, monkeypatch):
    """The astrology probe must not append the three figures to its text."""
    got = run("mood", STATE, tmp_path, monkeypatch)
    assert "Плутон" in got["text"]
    assert "фізичний" not in got["text"] and "Показники" not in got["text"]
    assert "biorhythms" not in got["value"]


def test_bio_probe_carries_no_astrology(tmp_path, monkeypatch):
    """And the biorhythm probe names no planet."""
    got = run("bio", STATE, tmp_path, monkeypatch)
    assert "фізичний" in got["text"]
    assert "Плутон" not in got["text"] and "Місяць" not in got["text"]
    assert got["id"] == "bio"


def test_both_say_so_when_the_morning_has_not_run(tmp_path, monkeypatch):
    stale = {**STATE, "day": "2000-01-01"}
    assert "ще не" in run("mood", stale, tmp_path, monkeypatch)["text"]
    assert "ще не" in run("bio", stale, tmp_path, monkeypatch)["text"]


def test_bio_without_a_conclusion_still_reports_the_figures(tmp_path, monkeypatch):
    got = run("bio", {**STATE, "bio_conclusion": ""}, tmp_path, monkeypatch)
    assert "фізичний" in got["text"] and got["value"]["fresh"] is True


# --- t1161: the --only bio run must leave today's figures where the probe looks -------------

def _bio_run(monkeypatch, tmp_path, existing_state):
    import sys
    sys.path.insert(0, str(ROOT / "status"))
    import mood
    f = tmp_path / "mood.json"
    f.write_text(json.dumps(existing_state, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(mood, "state_path",
                        lambda key: f if key == "state" else tmp_path / key)
    monkeypatch.setattr(mood, "write_biorhythms",
                        lambda day, computed: {"figures": "", "conclusion": "Тіло просить спокою.",
                                               "raw": "сире"})
    monkeypatch.setattr(mood, "log_run", lambda *a, **kw: None)
    monkeypatch.setattr(mood, "send", lambda *a, **kw: True)
    monkeypatch.setattr(mood.sys, "argv", ["mood.py", "--only", "bio", "--day", TODAY])
    assert mood.main() == 0
    return json.loads(f.read_text(encoding="utf-8"))


def test_only_bio_updates_yesterdays_state(monkeypatch, tmp_path):
    """TC1 (t1161): the probe compares day to today — without this write it answers
    «ще не рахувались» every day v1 stays stopped."""
    st = _bio_run(monkeypatch, tmp_path,
                  {"day": "2026-11-01", "biorhythms": "старі цифри",
                   "bio_conclusion": "старе", "summary": "вчорашнє читання"})
    assert st["day"] == TODAY
    assert st["biorhythms"] and st["biorhythms"] != "старі цифри"
    assert st["bio_conclusion"] == "Тіло просить спокою."
    assert st.get("summary", "") == "", "вчорашнє астрочитання не сміє носити сьогоднішню дату"


def test_only_bio_keeps_todays_astrology(monkeypatch, tmp_path):
    """TC2 (t1161): today's summary already written → the bio run touches only its own half."""
    st = _bio_run(monkeypatch, tmp_path,
                  {"day": TODAY, "biorhythms": "", "bio_conclusion": "",
                   "summary": "сьогоднішнє читання"})
    assert st["day"] == TODAY
    assert st["summary"] == "сьогоднішнє читання"
    assert st["bio_conclusion"] == "Тіло просить спокою."


# t1277 — the /mood probe must show today's v2 reading. Since the cutover nothing writes a
# v1 summary, and the 08:20 bio run re-dates astro.state with summary="" — so the probe
# said «ще не читався» every day, hours after the reading went out.
V2_READING = ("ДЕНЬ\nДень тримає рівно. [p1,p2]\n\nПРОГНОЗ\nзранку — спокій. [w1]\n\n"
              "ОСНОВА\nw1 Сонце 15°43' Стрілець")


def run2(probe: str, v1: dict, v2, tmp_path: Path, monkeypatch) -> dict:
    f1 = tmp_path / "mood.json"
    f1.write_text(json.dumps(v1, ensure_ascii=False), encoding="utf-8")
    f2 = tmp_path / "mood-v2.json"
    if isinstance(v2, dict):
        f2.write_text(json.dumps(v2, ensure_ascii=False), encoding="utf-8")
    elif isinstance(v2, str):
        f2.write_text(v2, encoding="utf-8")
    files = {"astro2.state": f2}
    monkeypatch.setattr(noosconf, "path", lambda key, *a, **k: files.get(key, f1))
    buf = io.StringIO()
    with redirect_stdout(buf):
        runpy.run_path(str(PROBES / f"{probe}.py"), run_name="probe")
    return json.loads(buf.getvalue())


def test_mood_probe_serves_todays_v2_reading(tmp_path, monkeypatch):
    v1 = {**STATE, "summary": ""}          # what the 08:20 bio run leaves behind
    v2 = {"day": TODAY, "reading": V2_READING}
    got = run2("mood", v1, v2, tmp_path, monkeypatch)
    assert "ще не" not in got["text"]
    assert "День тримає рівно" in got["text"]
    assert "ОСНОВА" not in got["text"] and "15°43" not in got["text"]
    assert got["value"]["fresh"] is True


def test_mood_probe_stale_v2_falls_back_to_v1(tmp_path, monkeypatch):
    v2 = {"day": "2000-01-01", "reading": V2_READING}
    got = run2("mood", STATE, v2, tmp_path, monkeypatch)
    assert "Плутон" in got["text"] and "День тримає" not in got["text"]


def test_mood_probe_torn_v2_falls_back_to_v1(tmp_path, monkeypatch):
    got = run2("mood", STATE, '{"day": "' + TODAY + '", "readi', tmp_path, monkeypatch)
    assert got["ok"] is True and got["severity"] == "info"
    assert "Плутон" in got["text"]


def test_mood_probe_strips_audit_markers(tmp_path, monkeypatch):
    """t1284 — the stored v2 reading carries inline audit markers ([p1,p2], [w1]); mood2's
    own sender strips them before anything is spoken, and the probe must do the same —
    the markers belong to the log, not to /mood or the digest."""
    v1 = {**STATE, "summary": ""}
    v2 = {"day": TODAY, "reading": V2_READING}
    got = run2("mood", v1, v2, tmp_path, monkeypatch)
    assert "[p1" not in got["text"] and "[w1]" not in got["text"]
    assert "День тримає рівно." in got["text"]


# t1287 — the 08:20 bio timer path must be guarded from its first config read: birth_data
# raising SystemExit (or facts crashing) before the t1274 nets was a silent morning.

def test_only_bio_reports_when_birth_data_is_unconfigured(monkeypatch, tmp_path):
    """TC1 (t1287): astro.birth unconfigured → report_failure speaks, main returns 1,
    nothing escapes to kill the unit silently."""
    import sys
    sys.path.insert(0, str(ROOT / "status"))
    import mood

    def no_birth():
        raise SystemExit("astro.birth у config.local.json не заповнено")

    reported = []
    monkeypatch.setattr(mood, "report_failure", lambda text: reported.append(text))
    monkeypatch.setattr(mood.astro, "birth_data", no_birth)
    monkeypatch.setattr(mood.sys, "argv", ["mood.py", "--only", "bio", "--day", TODAY])
    assert mood.main() == 1
    assert reported, "збій до першої сітки мусить сказати про себе в чат"


def test_only_bio_reads_no_ephemeris(monkeypatch, tmp_path):
    """TC2 (t1287): the bio-only run computes no transit day — its own comment promised
    «no ephemeris reading», and the unguarded facts() call widened the crash window."""
    import pytest, sys
    sys.path.insert(0, str(ROOT / "status"))
    import mood
    monkeypatch.setattr(mood.astro, "facts",
                        lambda day: pytest.fail("bio-only не сміє читати ефемериди"))
    st = _bio_run(monkeypatch, tmp_path,
                  {"day": TODAY, "biorhythms": "", "bio_conclusion": "", "summary": ""})
    assert st["bio_conclusion"] == "Тіло просить спокою."
