"""t1051 — forecast pipeline regressions: yesterday's context after --resume, partial
persistence when a stage dies, and no owner-portrait leak into another subject's chart."""
import importlib.util
from datetime import date
from pathlib import Path

import pytest

# loaded by file path: `import mood` resolves to status/probes/mood.py once another test
# puts status/probes on sys.path
ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("noos_mood", ROOT / "status" / "mood.py")
mood = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mood)


LOG = """\
===== 2026-10-30 =====

--- підсумок ---
ПІДСУМОК: старий текст дня.

===== 2026-10-30 =====

--- підсумок (перероблено) ---
ПІДСУМОК: перероблений текст дня.
"""


def test_yesterday_block_sees_resumed_summary(monkeypatch, tmp_path):
    """TC1: the morning after a --resume run, yesterday's (reworked) summary is found."""
    log = tmp_path / "mood.log"
    log.write_text(LOG, encoding="utf-8")
    monkeypatch.setattr(mood, "state_path", lambda key: log)
    block = mood.yesterday_block(date(2026, 10, 31))
    assert "перероблений текст дня" in block


def stub_context(monkeypatch):
    monkeypatch.setattr(mood, "yesterday_block", lambda d: "")
    monkeypatch.setattr(mood, "calibration", lambda: "")
    monkeypatch.setattr(mood, "life_context", lambda: "")
    monkeypatch.setattr(mood, "reference_block", lambda d: "")
    monkeypatch.setattr(mood.astro, "day_focus", lambda d: {})
    monkeypatch.setattr(mood.astro, "focus_lines", lambda f, d: "")
    monkeypatch.setattr(mood.astro, "glossary_lines", lambda: "")


def test_write_forecast_failure_keeps_what_was_paid_for(monkeypatch):
    """TC2, in the three-stage shape (t1126): the writing call dies and the pick survives
    in `partial`, so --resume does not pay for it twice."""
    calls = []

    def fake_run(prompt, model="", timeout=0):
        calls.append(prompt)
        if len(calls) == 1:
            return "ДУГА\nробота тягне\n\nПРОГНОЗИ\nдо обіду | лист | перепитають\n"
        raise RuntimeError("виклик не вдався")

    monkeypatch.setattr(mood, "run_claude", fake_run)
    stub_context(monkeypatch)
    partial = {}
    with pytest.raises(RuntimeError):
        mood.write_forecast("НАТАЛ", date(2026, 10, 31), [], partial=partial)
    assert "вибір" in partial and "робота тягне" in partial["вибір"]


def test_a_failed_check_keeps_the_written_reading(monkeypatch):
    """The check is the third call and the least important: if it dies, the reading that was
    written still goes out — losing the morning over an editor is worse than an unchecked
    line (t1126)."""
    calls = []
    written = ("ДЕНЬ\nпонеділок, у якому легко бути почутим не так\n\n"
               "ПРОГНОЗ\nдо обіду | лист, де перепитають | про гроші\n\n"
               "ДІЯ\nнічого не підписувати\n\nДУГА\nробота тягне з вересня\n")

    def fake_run(prompt, model="", timeout=0):
        calls.append(prompt)
        if len(calls) == 1:
            return "ДУГА\nробота тягне\n\nПРОГНОЗИ\nдо обіду | лист | перепитають\n"
        if len(calls) == 2:
            return written
        raise RuntimeError("редактор не відповів")

    monkeypatch.setattr(mood, "run_claude", fake_run)
    stub_context(monkeypatch)
    got = mood.write_forecast("НАТАЛ", date(2026, 10, 31), [])
    assert "легко бути почутим" in got["day"]
    assert len(got["claim_list"]) == 1 and got["claim_list"][0]["window"] == "до обіду"


def test_subject_never_inherits_owner_portrait(monkeypatch, tmp_path):
    """TC3: a subject with no natal_file of their own gets the computed chart only."""
    portrait = tmp_path / "natal.md"
    portrait.write_text("# портрет\nВласник: дуже особисте\n", encoding="utf-8")

    def fake_conf(key, default=None):
        if key == "astro.natal_file":
            return str(portrait)
        return default if not key.startswith("astro.subjects.") else None

    monkeypatch.setattr(mood.astro, "conf", fake_conf)
    monkeypatch.setattr(mood, "conf", fake_conf)
    monkeypatch.setattr(mood.astro, "natal_chart", lambda: None)
    monkeypatch.setattr(mood.astro, "natal_lines", lambda c: "ОБЧИСЛЕНА КАРТА")

    monkeypatch.setattr(mood.astro, "SUBJECT", "ghost")
    assert mood.natal_text() == "ОБЧИСЛЕНА КАРТА"

    monkeypatch.setattr(mood.astro, "SUBJECT", None)
    assert "дуже особисте" in mood.natal_text()


# --- t1199: the headless call is text-in, text-out ------------------------------------------
# The stages whose prompt embeds the forwarded astrologer's text run on run_claude, and a
# call with default tool access can be told by that text to read a file. The bots' inbox
# already disables tools; the pipeline must do the same.

def test_run_claude_disables_tools(monkeypatch):
    """TC1 — the regression: --allowedTools \"\" is on the command, like inbox.py."""
    seen = {}

    class Done:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return Done()

    monkeypatch.setattr(mood.subprocess, "run", fake_run)
    assert mood.run_claude("привіт", model="sonnet") == "ok"
    cmd = seen["cmd"]
    assert "--allowedTools" in cmd
    assert cmd[cmd.index("--allowedTools") + 1] == ""
    # TC2 — the rest of the call is what it was
    assert cmd[:2] == ["claude", "-p"]
    assert "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--model") + 1] == "sonnet"


import sys

# --- t1328: --show respects --subject --------------------------------------------------------

def _show(monkeypatch, capsys, tmp_path, argv):
    """Run main() with only the --show branch reachable; astro.state maps into tmp."""
    monkeypatch.setattr(mood, "path", lambda key, *a: tmp_path / "mood.json")
    monkeypatch.setattr(mood.astro, "SUBJECT", None)
    monkeypatch.setattr(sys, "argv", ["mood.py"] + argv)
    mood.main()
    return capsys.readouterr().out


def test_show_prints_the_subjects_state_not_the_owners(tmp_path, monkeypatch, capsys):
    """TC1 — the regression: --subject kira must show mood-kira.json, not mood.json."""
    (tmp_path / "mood.json").write_text('{"whose": "owner"}', encoding="utf-8")
    (tmp_path / "mood-kira.json").write_text('{"whose": "kira"}', encoding="utf-8")
    out = _show(monkeypatch, capsys, tmp_path, ["--show", "--subject", "kira"])
    assert "kira" in out and "owner" not in out


def test_show_without_subject_prints_the_owners_state(tmp_path, monkeypatch, capsys):
    """TC2 — the default stays the owner's file."""
    (tmp_path / "mood.json").write_text('{"whose": "owner"}', encoding="utf-8")
    out = _show(monkeypatch, capsys, tmp_path, ["--show"])
    assert "owner" in out


def test_show_missing_subject_state_does_not_fall_back(tmp_path, monkeypatch, capsys):
    """TC3 — no mood-kira.json means «ще немає», never the owner's reading."""
    (tmp_path / "mood.json").write_text('{"whose": "owner"}', encoding="utf-8")
    out = _show(monkeypatch, capsys, tmp_path, ["--show", "--subject", "kira"])
    assert "owner" not in out and "немає" in out
