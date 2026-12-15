"""t1140 — the v2 scaffold must be unable to touch v1.

Phase 0 of docs/astro-v2-reference.md. There is no content in v2 yet; what these tests guard
is the plumbing, because every way this could go wrong is irreversible: a run that appends to
v1's log, a silent fallback to v1's paths when the configuration is missing, a second
ephemeris that makes the two readings incomparable, or an empty prompt read as an instruction.
"""
import hashlib
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

import astro_learn
import mood2
import mood
import astro

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_wider_horizons(monkeypatch):
    """No month and no year unless a test asks for them (t1195).

    The wider horizons are read from the owner's own reference store, and a test must never
    depend on what he forwarded this month — nor pay for a model call to parse it.
    """
    monkeypatch.setattr(astro_learn, "covering", lambda day: {})
DAY = date(2026, 11, 11)

V1_FILES = ["status/state/mood.log", "status/state/mood.json",
            "status/state/forecast-claims.jsonl"]


def _digests():
    """What every v1 state file looks like right now — missing ones included, so a v2 run
    that *creates* one is caught as surely as one that appends."""
    out = {}
    for rel in V1_FILES:
        f = ROOT / rel
        out[rel] = hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None
    return out


# A reference day small enough to reason about: one loud window, no void, no natal hit — so
# the fidelity counts in check_items have exactly one thing to agree about.
FAKE_REFERENCE = ("Пн 3мар с 10:00 до 12:00\n"
                  "✤✤✤ Влияет Сатурн в 7 доме. Якесь трактування. (☽9°♍△♄9°♉)\n")
FAKE_ITEMS = [{"id": "p1", "kind": "window", "from": "10:00", "to": "12:00", "weight": 3,
               "bodies": "Сатурн", "house": "7", "formula": "(☽9°♍△♄9°♉)",
               "meaning": "Якесь трактування.", "natal": None, "span": None}]


def canned(stage, prompt):
    """What each stage would answer, in the shape the next stage requires."""
    if stage == "read":
        return json.dumps(FAKE_ITEMS, ensure_ascii=False)
    if stage == "pick":
        return json.dumps({"ids": ["p1"], "frame": "p1", "order": "одне вікно",
                           "drop": "нічого"}, ensure_ascii=False)
    return ("ДЕНЬ\nДоба одного вікна. [p1]\n\n"
            "ПРОГНОЗ\nзранку | Сатурн у домі себе — тягне тиснути й доводити своє [p1]\n\n"
            "АКЦЕНТ\nзранку | голосне в добі: впертість, що приймає себе за правоту [p1]\n\n"
            "ДІЯ\nНе плутай впертість із правотою. [p1]\n\n"
            "ПЕРІОД\nнічого довгого зараз не тримається\n\n"
            "ОСНОВА\np1 10:00-12:00 ✤✤✤ (☽9°♍△♄9°♉)\n")


@pytest.fixture
def staged(tmp_path, monkeypatch):
    """A v2 whose own paths live in tmp_path and whose model calls are canned."""
    calls = []

    def fake_call(stage, prompt):
        calls.append((stage, prompt))
        return canned(stage, prompt)

    monkeypatch.setattr(mood2, "call", fake_call)
    monkeypatch.setattr(mood2, "state_path",
                        lambda key: tmp_path / f"astro2-{key}")
    monkeypatch.setattr(mood2, "reference_text", lambda day: FAKE_REFERENCE)
    return calls, tmp_path


# --- TC1, TC2: v1 is untouchable -----------------------------------------------------------

def test_dry_run_writes_nothing(staged):
    """TC1 — the whole pipeline, no state of its own written, nothing sent."""
    calls, tmp = staged
    before = _digests()
    parts = mood2.run(DAY, dry_run=True)
    # every stage is paid for except `wide`, which costs nothing on a day with no month and
    # no year on file (t1195) — and still reports itself in the result
    assert [c[0] for c in calls] == [s for s in mood2.stages() if s != "wide"]
    assert list(parts) == mood2.stages()
    assert not list(tmp.iterdir()), "dry run wrote files"
    assert _digests() == before


def test_run_writes_only_its_own_paths(staged):
    """TC2 — a real run leaves every v1 state file byte-identical."""
    calls, tmp = staged
    before = _digests()
    mood2.run(DAY)
    assert _digests() == before
    written = sorted(p.name for p in tmp.iterdir())
    assert written == ["astro2-log", "astro2-state"]
    state = json.loads((tmp / "astro2-state").read_text())
    assert state["day"] == DAY.isoformat()
    assert state["stages"]["day"].startswith("ДЕНЬ")
    assert state["reading"] == state["stages"]["day"], "the state keeps the markers"


def test_configured_paths_are_separate_and_named():
    """TC2 — the configured paths themselves live apart from v1's, and say so in the name."""
    for key in ("log", "state", "claims"):
        p = mood2.state_path(key)
        assert "status/state" in p.as_posix()
        assert "v2" in p.name, f"{key}: {p.name} does not say which version wrote it"
        assert p != mood.state_path(key)
    assert mood2.claims_file() != mood.claims_file()


# --- TC3: no silent prompt ------------------------------------------------------------------

def test_missing_prompt_names_the_file(monkeypatch, tmp_path):
    """TC3 — a stage with no prompt file is an error naming the path it looked for."""
    monkeypatch.setattr(mood2, "prompts_dir", lambda: tmp_path)
    with pytest.raises(mood2.MissingPrompt) as e:
        mood2.prompt_text("read")
    assert str(tmp_path / "read.md") in str(e.value)


def test_every_configured_stage_has_a_prompt():
    for stage in mood2.stages():
        assert mood2.prompt_text(stage).strip(), f"{stage}: empty prompt"


def test_placeholders_block_sending(monkeypatch, tmp_path):
    """A stub prompt must never be able to speak, whatever phase the work is in.

    Phase 1 filled every prompt (t1143), so the guard is exercised against a stub made for
    the test rather than against the real directory — the mechanism is what matters, and it
    is what the next phase will lean on again.
    """
    sent = []
    monkeypatch.setattr(mood, "send",
                        lambda text, role="mood", voice=None, profile=None:
                        sent.append(text) or True)
    monkeypatch.setattr(mood2, "prompts_dir", lambda: tmp_path)
    for stage in mood2.stages():
        (tmp_path / f"{stage}.md").write_text("справжній промпт", encoding="utf-8")
    (tmp_path / "day.md").write_text(f"{mood2.PLACEHOLDER_MARK}. Ще не написано.",
                                     encoding="utf-8")
    assert "day" in mood2.placeholders()
    with pytest.raises(mood2.NotReady):
        mood2.send("читання")
    assert sent == []


def test_filled_prompt_substitutes_every_variable(monkeypatch, tmp_path):
    monkeypatch.setattr(mood2, "prompts_dir", lambda: tmp_path)
    (tmp_path / "read.md").write_text("дата {{ДАТА}}, факти {{ФАКТИ}}, еталон {{ЕТАЛОН}}")
    got = mood2.fill("read", ДАТА="2026-11-11", ФАКТИ="Ф", ЕТАЛОН="Е")
    assert got == "дата 2026-11-11, факти Ф, еталон Е"
    assert "{{" not in got


# --- TC4: one ephemeris ---------------------------------------------------------------------

def test_facts_come_from_the_same_ephemeris():
    """TC4 — v2's fact text is v1's, for a fixed date, to the byte."""
    assert mood2.fact_text(DAY) == mood.fact_lines(astro.facts(DAY))


def test_v2_has_no_ephemeris_of_its_own():
    """The same rule, structurally: a second sky would be a second source of truth."""
    src = (ROOT / "status" / "mood2.py").read_text()
    assert "swisseph" not in src and "import swe" not in src
    assert "import astro" in src


# --- TC5: no fallback -----------------------------------------------------------------------

def test_refuses_without_its_config_block(monkeypatch):
    """TC5 — unconfigured means stop, not «write where v1 writes»."""
    monkeypatch.setattr(mood2, "conf", lambda key, default=None: None)
    for call in (mood2.require_config, mood2.stages, mood2.claims_file,
                 lambda: mood2.run(DAY)):
        with pytest.raises(mood2.Unconfigured):
            call()


def test_empty_config_block_is_also_a_refusal(monkeypatch):
    monkeypatch.setattr(mood2, "conf", lambda key, default=None: {} if key == "astro2" else default)
    with pytest.raises(mood2.Unconfigured):
        mood2.require_config()


# --- TC6: the record stays honest -----------------------------------------------------------

def test_as_is_document_names_every_v1_prompt():
    """TC6 — the v1 record cannot quietly go stale on a prompt it never mentioned."""
    doc = (ROOT / "docs" / "astro-v1-asis.md").read_text()
    missing = [p.name for p in sorted((ROOT / "status" / "mood").glob("*.md"))
               if p.name not in doc]
    assert not missing, f"not named in docs/astro-v1-asis.md: {missing}"


# --- the entry point itself ------------------------------------------------------------------

def test_cli_facts_needs_no_model():
    """`--facts` is the one path a person can run without paying for a call."""
    out = subprocess.run([sys.executable, str(ROOT / "status" / "mood2.py"), "--facts",
                          "--day", DAY.isoformat()],
                         capture_output=True, text=True, timeout=120, cwd=str(ROOT))
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip(), "no facts printed"


def test_cli_send_refuses_while_any_prompt_is_a_stub(monkeypatch, tmp_path, capsys):
    """`--send` exits 2 and delivers nothing rather than speaking a stub out loud."""
    sent = []
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    for stage in mood2.stages():
        (prompts / f"{stage}.md").write_text("справжній промпт", encoding="utf-8")
    (prompts / "day.md").write_text(f"{mood2.PLACEHOLDER_MARK}. Ще не написано.",
                                    encoding="utf-8")
    monkeypatch.setattr(mood2, "prompts_dir", lambda: prompts)
    monkeypatch.setattr(mood2, "call", canned)
    monkeypatch.setattr(mood2, "state_path", lambda key: tmp_path / f"astro2-{key}")
    monkeypatch.setattr(mood2, "reference_text", lambda day: FAKE_REFERENCE)
    monkeypatch.setattr(mood, "send",
                        lambda text, role="mood", voice=None, profile=None:
                        sent.append(text) or True)
    monkeypatch.setattr(sys, "argv", ["mood2.py", "--day", DAY.isoformat(), "--send"])
    assert mood2.main() == 2
    assert sent == []
    assert "t1143" in capsys.readouterr().err


def test_cli_send_delivers_once_the_prompts_are_real(monkeypatch, tmp_path):
    """And the other half: with phase 1 finished, --send actually speaks (t1143)."""
    sent = []
    monkeypatch.setattr(mood2, "call", canned)
    monkeypatch.setattr(mood2, "state_path", lambda key: tmp_path / f"astro2-{key}")
    monkeypatch.setattr(mood2, "reference_text", lambda day: FAKE_REFERENCE)
    monkeypatch.setattr(mood, "send",
                        lambda text, role="mood", voice=None, profile=None:
                        sent.append(text) or True)
    monkeypatch.setattr(sys, "argv", ["mood2.py", "--day", DAY.isoformat(), "--send"])
    assert mood2.main() == 0
    assert len(sent) == 1 and "[p1]" not in sent[0], "the audit markers are not for the ear"


# --- a stage that dies says so ----------------------------------------------------------------

def test_timed_out_stage_names_itself(monkeypatch):
    """A placeholder prompt hit the 420 s call ceiling on the first real run and the entry
    point answered with a raw TimeoutExpired traceback. The stage has to name itself."""
    def boom(prompt, model="", timeout=0):
        raise subprocess.TimeoutExpired(cmd=["claude"], timeout=timeout)

    monkeypatch.setattr(mood, "run_claude", boom)
    with pytest.raises(mood2.StageFailed) as e:
        mood2.call("day", "промпт")
    assert "day" in str(e.value) and "420" in str(e.value)


def test_failed_stage_exits_three_and_writes_nothing(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(mood2, "reference_text", lambda day: FAKE_REFERENCE)
    monkeypatch.setattr(mood2, "state_path", lambda key: tmp_path / f"astro2-{key}")
    monkeypatch.setattr(mood2, "call",
                        lambda stage, prompt: (_ for _ in ()).throw(
                            mood2.StageFailed(f"стадія «{stage}» не відповіла за 420 с")))
    monkeypatch.setattr(sys, "argv", ["mood2.py", "--day", DAY.isoformat()])
    assert mood2.main() == 3
    assert not list(tmp_path.iterdir())
    assert "read" in capsys.readouterr().err


# --- t1196: a missing reading is announced where the reading lives --------------------------
# 16 November: the 08:15 run stopped for want of his calendar and said so in the main chat.
# He waits in Zirka's — «Не бачив від Зірки гороскоп сьогодні» — and a silent chat looks
# exactly like a chat whose message was missed.

def _failure_command(monkeypatch, tmp_path, bots=True):
    seen = {}
    # the repeat memo (t1360) is per day and lives in real state — point it at tmp, or one
    # test silences the next and nothing reaches notify at all
    monkeypatch.setattr(mood2, "NOTICE_MEMO", tmp_path / "mood2-notices.json")

    def fake_run(args, **kw):
        seen["args"] = args
        class R:                                              # noqa: D401 - a stub result
            returncode = 0
        return R()

    monkeypatch.setattr(mood2.subprocess, "run", fake_run)
    if not bots:
        real = mood2.conf
        monkeypatch.setattr(mood2, "conf", lambda key, *a, **kw:
                            None if key.startswith("telegram.bots") else real(key, *a, **kw))
    mood2.report_failure("читання не склалось")
    return seen["args"]


def test_the_failure_speaks_in_her_chat_and_her_voice(monkeypatch, tmp_path):
    """TC1 — the regression: the notice goes where the reading goes."""
    args = _failure_command(monkeypatch, tmp_path)
    assert "--bot" in args and args[args.index("--bot") + 1] == "mood"
    assert "--voice-profile" in args
    assert args[args.index("--voice-profile") + 1] == mood2.conf2("voice_profile",
                                                                 "zorya-reading")
    assert args[-1] == "читання не склалось"


def test_without_a_bot_of_its_own_it_still_goes_out(monkeypatch, tmp_path):
    """TC2 — a plain setup keeps the main bot."""
    args = _failure_command(monkeypatch, tmp_path, bots=False)
    assert "--bot" not in args
    assert args[-1] == "читання не склалось"


def test_a_broken_notify_cannot_raise(monkeypatch):
    """TC3 — the run's own exit code must survive a failing notify."""
    def boom(*a, **kw):
        raise OSError("notify.sh зник")

    monkeypatch.setattr(mood2.subprocess, "run", boom)
    mood2.report_failure("читання не склалось")


# --- t1200: any crash under --send still speaks ---------------------------------------------
# main() caught only the typed pipeline errors; disk full in log_run or a vanished claude
# binary died with a raw traceback and report_failure never ran — the silent morning t1160
# and t1196 were written to close, reachable through every untyped exception class.

def _crashing_main(monkeypatch, exc, send=True):
    said = []

    def fake_run(day, dry_run=False, note=None):
        raise exc

    monkeypatch.setattr(mood2, "require_config", lambda: None)
    monkeypatch.setattr(mood2, "run", fake_run)
    monkeypatch.setattr(mood2, "report_failure", lambda text: said.append(text))
    argv = ["mood2.py", "--day", DAY.isoformat()] + (["--send"] if send else [])
    monkeypatch.setattr(sys, "argv", argv)
    return mood2.main(), said


def test_an_untyped_crash_reports_and_exits_six(monkeypatch):
    """TC1 — the regression: disk full must not leave the morning silent."""
    code, said = _crashing_main(monkeypatch, OSError("диск повний"))
    assert code == 6
    assert said and "OSError" in said[0] and "диск повний" in said[0]


def test_without_send_the_crash_stays_in_the_terminal(monkeypatch, capsys):
    """TC2 — a manual run speaks to the terminal, not to her chat."""
    code, said = _crashing_main(monkeypatch, OSError("диск повний"), send=False)
    assert code == 6
    assert said == []
    assert "диск повний" in capsys.readouterr().err


def test_no_calendar_keeps_its_own_code(monkeypatch, capsys):
    """TC3 — the typed branches stay first and keep their codes."""
    code, said = _crashing_main(monkeypatch, mood2.NoCalendar("календаря немає"))
    assert code == 4
    assert said and "Ранкового читання сьогодні немає" in said[0]


# --- t1281: a config/prompt error under --send speaks too -----------------------------------
# The (Unconfigured, MissingPrompt, NotReady) tier was the one tier without report_failure:
# a deleted stage prompt or a clobbered astro2 block killed the 08:15 run with one journal
# line, and Zirka's chat stayed silent — the exact failure t1160/t1196/t1200 closed for
# every other error class.

def test_a_missing_prompt_under_send_reports(monkeypatch):
    """TC1 — the regression: a configuration error must not leave the morning silent."""
    code, said = _crashing_main(monkeypatch, mood2.MissingPrompt("немає промпту «day»"))
    assert code == 2
    assert said and "немає промпту «day»" in said[0]


def test_a_missing_prompt_without_send_stays_in_the_terminal(monkeypatch, capsys):
    """TC2 — a manual run speaks to the terminal, not to her chat."""
    code, said = _crashing_main(monkeypatch, mood2.MissingPrompt("немає промпту «day»"),
                                send=False)
    assert code == 2
    assert said == []
    assert "немає промпту" in capsys.readouterr().err


def test_report_failure_survives_a_missing_astro2_block(monkeypatch, tmp_path):
    """t1286 — report_failure is the net under a missing/clobbered astro2 block (t1281),
    so it must not read that block through require_config: doing so re-raised Unconfigured,
    the exception escaped main(), and the 08:15 morning stayed silent."""
    calls = []
    monkeypatch.setattr(mood2, "NOTICE_MEMO", tmp_path / "mood2-notices.json")
    monkeypatch.setattr(mood2.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or None)
    monkeypatch.setattr(mood2, "conf",
                        lambda key, default=None: None if key == "astro2" else default)
    mood2.report_failure("читання не склалось")          # must not raise
    assert calls, "notify.sh мусить бути викликаний і без блоку astro2"
    assert "читання не склалось" in calls[0][-1]


# --- t1302: systemd's SIGTERM must land in report_failure, not kill the run silently -------

def test_sigterm_during_run_is_reported_not_silent(monkeypatch):
    """TC1+TC2 — the unit timeout arrives as SIGTERM mid-stage; main() must turn it
    into a reported failure. The guard assertion keeps a regression from killing
    pytest itself: with no handler installed the test fails there, loudly."""
    import os
    import signal

    said = []
    old = signal.getsignal(signal.SIGTERM)

    def fake_run(day, dry_run=False, note=None):
        h = signal.getsignal(signal.SIGTERM)
        assert callable(h) and h not in (signal.SIG_DFL, signal.SIG_IGN), \
            "main() не поставив обробник SIGTERM"
        os.kill(os.getpid(), signal.SIGTERM)     # systemd's kill, delivered to self
        return {}                                 # never reached: the handler raises

    try:
        monkeypatch.setattr(mood2, "require_config", lambda: None)
        monkeypatch.setattr(mood2, "run", fake_run)
        monkeypatch.setattr(mood2, "report_failure", lambda text: said.append(text))
        monkeypatch.setattr(sys, "argv", ["mood2.py", "--day", DAY.isoformat(), "--send"])
        code = mood2.main()
    finally:
        signal.signal(signal.SIGTERM, old)

    assert code == 6
    # "Terminated" specifically: the guard assertion above also lands in the generic
    # net, and a message merely saying «впало» would read a missing handler as green
    assert said and "Terminated" in said[0] and "Ранкове читання впало" in said[0]


# --- t1314 — save_state must write mood-v2.json atomically -----------------------------------

def test_save_state_is_atomic(tmp_path, monkeypatch):
    """A SIGTERM mid-write (t1302 plans for one) or a reader on the 2-minute inbox timer
    used to see a truncated mood-v2.json; both consumers read that as «no v2» and fell back
    to the empty v1 summary. The state must go through a temp file + os.replace."""
    target = tmp_path / "mood-v2.json"
    monkeypatch.setattr(mood2, "state_path", lambda key: target)
    mood2.save_state(date(2026, 12, 4), {"день": "старе читання"})

    seen = []
    import os as _os
    orig = _os.replace

    def spying_replace(src, dst):
        # at the rename, the target must still hold the previous valid state
        if str(dst) == str(target):
            seen.append(json.loads(target.read_text(encoding="utf-8")))
        return orig(src, dst)

    monkeypatch.setattr(_os, "replace", spying_replace)
    mood2.save_state(date(2026, 12, 5), {"день": "нове читання"})

    assert seen, "save_state must write via a temp file + os.replace, not in place"
    assert seen[0]["day"] == "2026-12-04", "the old state must stay whole until the rename"
    got = json.loads(target.read_text(encoding="utf-8"))
    assert got["day"] == "2026-12-05" and got["stages"]["день"] == "нове читання"
