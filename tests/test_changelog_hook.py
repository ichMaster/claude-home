"""t1173 — a readonly head must not hide the write behind it.

classify() used to return None whenever READONLY matched the start of the command, so
`cat > f <<EOF`, `tail x > y` and `cat a && rm b` never reached the change log — the daily
summary, /changes and the panel under-reported real changes.
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("changelog_hook", ROOT / "changelog" / "hook.py")
hook = importlib.util.module_from_spec(spec)
sys.modules["changelog_hook"] = hook
spec.loader.exec_module(hook)


def bash(cmd):
    return hook.classify({"tool_name": "Bash", "tool_input": {"command": cmd}})


def test_heredoc_write_is_logged():
    """TC1: the common `cat > file <<EOF` idiom is a file creation."""
    res = bash("cat > status/config-patch.json <<EOF\n{}\nEOF")
    assert res is not None and res[0] == "bash"


def test_redirect_after_read_is_logged():
    """TC2: a read piped into a file is a write."""
    assert bash("tail -100 app.log > /tmp/out.txt") is not None


def test_compound_rm_after_read_is_logged():
    """TC2: the rm after && must not hide behind the cat."""
    res = bash("cat a.txt && rm old.txt")
    assert res is not None
    assert "rm" in res[1]


def test_multiline_second_line_mutation_is_logged():
    """TC3: only the first line used to decide."""
    assert bash("cat a.txt\nrm old.txt") is not None


def test_pure_reads_stay_unlogged():
    """TC4: the suppression still works where it should."""
    for cmd in ("cat a.txt", "git status", "git log --oneline -5",
                "systemctl --user status noos-digest.timer", "sed -n '1,10p' f.py",
                "grep -rn pattern src/"):
        assert bash(cmd) is None, cmd


def test_plain_mutation_still_logged_with_verb():
    """TC5: nothing regressed for the simple case."""
    res = bash("rm -rf build")
    assert res is not None and res[1] == "rm"


# --- t1333: pure reads with stderr-to-/dev/null or read-only python stay unlogged -----------

def test_dev_null_redirect_is_not_a_write():
    """TC1 — the house idiom `… 2>/dev/null` used to log as «запис → /dev/null»."""
    for cmd in ("grep -c error app.log 2>/dev/null", "cat file 2>/dev/null",
                "ls -la 2>/dev/null", "find . -name '*.py' 2> /dev/null"):
        assert bash(cmd) is None, cmd


def test_readonly_python_calls_stay_unlogged():
    """TC2 — a word inside a path or flag is not a mutating subcommand."""
    for cmd in (".venv-voice/bin/python memory/facts.py list",
                ".venv-voice/bin/python status/mood.py --facts"):
        assert bash(cmd) is None, cmd


def test_real_writes_still_logged():
    """TC3 — the narrowing must not lose genuine writes."""
    for cmd in ("some-tool 2>>err.log",
                "tail -100 app.log > /tmp/out.txt",
                ".venv-voice/bin/python memory/ingest.py",
                '.venv-voice/bin/python memory/facts.py add "x"',
                '.venv-voice/bin/python tasks/store.py add "x"'):
        assert bash(cmd) is not None, cmd


# --- t1336: the t1333 narrowing must not lose facts.py pin or a `-m` ingest run --------------

def test_facts_pin_is_logged():
    """TC1 — pin rewrites a fact file and changes what enters the system prompt."""
    assert bash(".venv-voice/bin/python memory/facts.py pin a1b2 2") is not None


def test_module_ingest_is_logged():
    """TC2 — `python -m memory.ingest` mutates the index exactly like ingest.py."""
    assert bash("python3 -m memory.ingest --rebuild") is not None


def test_widening_keeps_reads_unlogged():
    """TC3 — edge: the t1333 reads stay reads, and a --pin flag is not a subcommand."""
    for cmd in (".venv-voice/bin/python memory/facts.py list",
                ".venv-voice/bin/python status/mood.py --facts",
                "python3 tool.py --pin 2>/dev/null"):
        assert bash(cmd) is None, cmd


# --- t1342: every mutating store.py verb leaves a changelog line, not only add ---------------

def test_store_done_is_logged():
    """TC1 — the documented /done flow modifies tasks.jsonl and must be recorded."""
    assert bash(".venv-voice/bin/python tasks/store.py done t5") is not None


def test_every_store_mutator_is_logged():
    """TC2 — defer/start/stop/cancel/link/unlink/edit/block all write the log too."""
    for verb in ("defer t5 'завтра'", "start t5", "stop t5", "cancel t5",
                 "link t5 ev1 a b", "unlink t5 ev1", "edit t5 --title x", "block t5 on"):
        assert bash(f".venv-voice/bin/python tasks/store.py {verb}") is not None, verb


def test_readonly_store_calls_stay_unlogged():
    """TC3 — edge: list/spent/similar are lookups, not changes."""
    for cmd in (".venv-voice/bin/python tasks/store.py list --all",
                ".venv-voice/bin/python tasks/store.py spent",
                ".venv-voice/bin/python tasks/store.py similar 'акваріум'"):
        assert bash(cmd) is None, cmd
