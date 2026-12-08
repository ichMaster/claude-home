"""t1081 — memory/facts.py is loadable as a module without its CLI firing.

The panel (`panel/memory_screen.py`) executes the file by path to borrow `load()`; an
unguarded dispatch meant every /memory view printed the whole fact store — address, birth
data — into the panel's journal.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = str(ROOT / ".venv-voice" / "bin" / "python")
FACTS = str(ROOT / "memory" / "facts.py")

sys.path.insert(0, str(ROOT / "panel"))

import memory_screen                                                     # noqa: E402


def test_loading_the_module_prints_nothing(monkeypatch, capsys):
    """t1081 TC1/TC2 — loading the way the panel does runs no command and prints nothing."""
    monkeypatch.setattr(sys, "argv", ["panel/server.py"])
    mod = memory_screen._facts_module()
    assert capsys.readouterr().out == "", "the CLI dispatch ran on module load"
    assert callable(mod.load) and callable(mod.prompt)


def test_the_cli_still_answers():
    """t1081 TC3 — run as a script, the dispatch still works (start.sh depends on it)."""
    out = subprocess.run([PY, FACTS, "prompt"], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0


# --- t1082 — rm/pin must not leave the facts directory --------------------------------

def run_cli(*args):
    return subprocess.run([PY, FACTS, *args], capture_output=True, text=True, timeout=60)


def hops_to(p: Path) -> str:
    """A traversal id: enough `..` to reach / from the facts dir, then the target."""
    return "/".join([".."] * 12) + str(p)


def test_rm_cannot_leave_the_facts_directory(tmp_path):
    """t1082 TC1 — the id arrives from the panel's unauthenticated form; before the fix
    this deleted the victim and exited 0."""
    victim = tmp_path / "victim.md"
    victim.write_text("не факт", encoding="utf-8")
    out = run_cli("rm", hops_to(tmp_path / "victim"))
    assert victim.exists(), "a traversal id deleted a file outside memory/facts"
    assert out.returncode != 0


def test_pin_cannot_leave_the_facts_directory(tmp_path):
    """t1082 TC2 — same hole: pin rewrote the pin line of an arbitrary .md."""
    victim = tmp_path / "victim.md"
    victim.write_text("---\npin: 1\n---\nтекст\n", encoding="utf-8")
    out = run_cli("pin", hops_to(tmp_path / "victim"), "2")
    assert victim.read_text(encoding="utf-8").startswith("---\npin: 1")
    assert out.returncode != 0


def test_fact_file_keeps_ids_inside_the_directory():
    """t1082 TC3."""
    mod = memory_screen._facts_module()
    assert mod.fact_file("../escape") is None
    assert mod.fact_file("a/b") is None
    got = mod.fact_file("plain-id")
    assert got is not None and got.name == "plain-id.md"


def test_rm_of_a_missing_fact_is_a_clean_refusal():
    """t1082 TC4 — a message and exit 1, not a traceback."""
    out = run_cli("rm", "no-such-fact-xyz")
    assert out.returncode != 0
    assert "Traceback" not in (out.stderr or "")


# --- t1083 — pin goes through the versioned atomic write -------------------------------

def test_repin_keeps_a_version_and_the_text(monkeypatch, tmp_path):
    """t1083 TC1/TC2 — a fact file is precious (t1080); repinning must keep the
    pre-change content as a version and touch only the pin line. Before the fix the
    rewrite was a raw write_text: no version, tearable."""
    import noosconf
    root = tmp_path / "repo"
    (root / "facts").mkdir(parents=True)
    store = tmp_path / "versions"
    monkeypatch.setattr(noosconf, "ROOT", root)
    real_conf = noosconf.conf

    def fake(key, default=None):
        if key == "versions.dir":
            return str(store)
        if key == "versions.files":
            return ["facts"]
        return real_conf(key, default)
    monkeypatch.setattr(noosconf, "conf", fake)

    f = root / "facts" / "one.md"
    f.write_text("---\npin: 1\ntags: \nadded: 2026-11-01\n---\nважливий текст\n",
                 encoding="utf-8")
    memory_screen._facts_module().set_pin(f, "2")

    got = f.read_text(encoding="utf-8")
    assert "pin: 2" in got and "важливий текст" in got
    copies = list(store.rglob("*.bin"))
    assert len(copies) == 1, "the pre-change content must be kept as a version"
    assert "pin: 1" in copies[0].read_text(encoding="utf-8")


# --- t1087: an invalid pin level must be refused before it reaches the file ------------

import pytest                                                            # noqa: E402

FACT = "---\npin: 1\ntags: \nadded: 2026-11-01\n---\nважливий текст\n"


def test_set_pin_refuses_a_non_numeric_level(tmp_path):
    """t1087 TC1 — `pin: high` in the file makes load() crash for every command, and
    start.sh silences the prompt's stderr, so the next restart loses all pinned facts."""
    f = tmp_path / "one.md"
    f.write_text(FACT, encoding="utf-8")
    with pytest.raises(ValueError):
        memory_screen._facts_module().set_pin(f, "high")
    assert f.read_text(encoding="utf-8") == FACT


def test_set_pin_refuses_an_out_of_range_level(tmp_path):
    """t1087 TC2 — numeric but outside 0..2 is refused the same way."""
    f = tmp_path / "one.md"
    f.write_text(FACT, encoding="utf-8")
    with pytest.raises(ValueError):
        memory_screen._facts_module().set_pin(f, "7")
    assert f.read_text(encoding="utf-8") == FACT


def test_cli_pin_with_bad_level_is_a_clean_refusal():
    """t1087 TC3 — the level is judged before the id, so no fact is touched or needed."""
    out = run_cli("pin", "no-such-fact-t1087", "high")
    assert out.returncode != 0
    assert "Traceback" not in (out.stderr or "")
    assert "0, 1 або 2" in (out.stderr or "")


def test_set_pin_still_accepts_the_valid_levels(tmp_path):
    """t1087 TC4 — strings and ints 0..2 keep working (the CLI passes strings)."""
    f = tmp_path / "one.md"
    f.write_text(FACT, encoding="utf-8")
    memory_screen._facts_module().set_pin(f, 0)
    assert "pin: 0" in f.read_text(encoding="utf-8")


# --- t1264 — one malformed pin must not empty the whole store --------------------------

def test_load_tolerates_a_non_numeric_pin(tmp_path, monkeypatch):
    """t1264 TC1 — a hand-edited pin like '1  # critical' reads as 0, not ValueError."""
    mod = memory_screen._facts_module()
    (tmp_path / "good.md").write_text(
        "---\npin: 2\ntags: \nadded: 2026-11-26\n---\nвласник любить каву\n",
        encoding="utf-8")
    (tmp_path / "bad.md").write_text(
        "---\npin: 1  # critical\ntags: \nadded: 2026-11-26\n---\nщось\n",
        encoding="utf-8")
    monkeypatch.setattr(mod, "DIR", tmp_path)
    facts = mod.load()
    pins = {f["id"]: f["pin"] for f in facts}
    assert pins == {"good": 2, "bad": 0}


def test_load_tolerates_a_stray_note_without_separator(tmp_path, monkeypatch):
    """t1264 TC2 — a plain note whose text contains 'pin: high' loads as pin 0."""
    mod = memory_screen._facts_module()
    (tmp_path / "note.md").write_text(
        "просто нотатка\npin: high priority\nбез роздільника\n", encoding="utf-8")
    monkeypatch.setattr(mod, "DIR", tmp_path)
    facts = mod.load()
    assert len(facts) == 1 and facts[0]["pin"] == 0


def test_prompt_survives_one_malformed_file(tmp_path, monkeypatch):
    """t1264 TC3 — the system prompt block keeps the good pinned facts."""
    mod = memory_screen._facts_module()
    (tmp_path / "good.md").write_text(
        "---\npin: 2\ntags: \nadded: 2026-11-26\n---\nвласник любить каву\n",
        encoding="utf-8")
    (tmp_path / "bad.md").write_text(
        "---\npin: напевно\n---\nщось\n", encoding="utf-8")
    monkeypatch.setattr(mod, "DIR", tmp_path)
    assert "власник любить каву" in mod.prompt()


# --- t1313 — one undecodable fact file must not empty the store -------------------------

def test_load_skips_an_undecodable_file(tmp_path, monkeypatch, capsys):
    """t1313 TC1/TC3 — a non-UTF-8 file is skipped with a stderr warning naming it; the
    good facts survive. Before the fix load() raised UnicodeDecodeError through every
    command and start.sh booted the session with zero pinned facts."""
    mod = memory_screen._facts_module()
    (tmp_path / "good.md").write_text(
        "---\npin: 2\ntags: \nadded: 2026-12-05\n---\nвласник любить каву\n",
        encoding="utf-8")
    (tmp_path / "broken.md").write_bytes(b"---\npin: 1\n---\n\xff\xfe\xd0 bad bytes\n")
    monkeypatch.setattr(mod, "DIR", tmp_path)

    facts = mod.load()

    assert [f["id"] for f in facts] == ["good"]
    assert "broken.md" in capsys.readouterr().err, "the skip must name the file"


def test_prompt_survives_an_undecodable_file(tmp_path, monkeypatch):
    """t1313 TC2 — the system prompt block keeps the good pinned facts."""
    mod = memory_screen._facts_module()
    (tmp_path / "good.md").write_text(
        "---\npin: 2\ntags: \nadded: 2026-12-05\n---\nвласник любить каву\n",
        encoding="utf-8")
    (tmp_path / "broken.md").write_bytes(b"\xff\xfe\x00\x01")
    monkeypatch.setattr(mod, "DIR", tmp_path)
    assert "власник любить каву" in mod.prompt()


# --- t1325: a malformed pin header is repaired, never silently kept -----------------------
# set_pin's old `re.sub(r"^pin: \d+", …)` matched none of the malformed headers
# _pin()/load() tolerate (pin: abc, pin:2, a missing line), wrote the file back
# byte-identical and let the CLI print «→ pin N» with exit 0 — both repair paths
# (CLI and the panel button) claimed success while the fact stayed out of the prompt.

def test_set_pin_repairs_a_non_numeric_header(tmp_path):
    """t1325 TC1: `pin: abc` becomes the requested level, body intact."""
    f = tmp_path / "one.md"
    f.write_text("---\npin: abc\ntags: \nadded: 2026-11-01\n---\nважливий текст\n",
                 encoding="utf-8")
    memory_screen._facts_module().set_pin(f, 1)
    got = f.read_text(encoding="utf-8")
    assert "pin: 1" in got and "pin: abc" not in got and "важливий текст" in got


def test_set_pin_repairs_a_spaceless_header(tmp_path):
    """t1325 TC2: a hand-edited `pin:2` is repaired too."""
    f = tmp_path / "one.md"
    f.write_text("---\npin:2\ntags: \nadded: 2026-11-01\n---\nтекст\n", encoding="utf-8")
    memory_screen._facts_module().set_pin(f, 0)
    assert "pin: 0" in f.read_text(encoding="utf-8")


def test_set_pin_inserts_a_missing_pin_line(tmp_path, monkeypatch):
    """t1325 TC3: a header without a pin line gets one, and load() reads it."""
    mod = memory_screen._facts_module()
    f = tmp_path / "one.md"
    f.write_text("---\ntags: \nadded: 2026-11-01\n---\nтекст\n", encoding="utf-8")
    mod.set_pin(f, 2)
    monkeypatch.setattr(mod, "DIR", tmp_path)
    assert [x["pin"] for x in mod.load()] == [2]


def test_set_pin_never_touches_a_pin_line_in_the_body(tmp_path):
    """t1325 TC4: only the header is repaired."""
    f = tmp_path / "one.md"
    f.write_text("---\npin: abc\ntags: \nadded: 2026-11-01\n---\nу тексті pin: 7 лишається\n",
                 encoding="utf-8")
    memory_screen._facts_module().set_pin(f, 1)
    got = f.read_text(encoding="utf-8")
    assert "pin: 1" in got and "pin: 7 лишається" in got


def test_set_pin_refuses_a_file_without_a_header(tmp_path):
    """t1325 TC5: no «---» separator → ValueError, file unchanged."""
    f = tmp_path / "one.md"
    f.write_text("просто нотатка без заголовка\n", encoding="utf-8")
    with pytest.raises(ValueError):
        memory_screen._facts_module().set_pin(f, 1)
    assert f.read_text(encoding="utf-8") == "просто нотатка без заголовка\n"


def test_add_refuses_an_out_of_range_pin(tmp_path, monkeypatch):
    """t1325 TC6: the creation path of the malformed state is closed."""
    import sys as _sys
    mod = memory_screen._facts_module()
    monkeypatch.setattr(mod, "DIR", tmp_path)
    monkeypatch.setattr(_sys, "argv", ["facts.py", "add", "тест", "--pin", "-1"])
    with pytest.raises(SystemExit):
        mod.main()
    assert list(tmp_path.glob("*.md")) == []
