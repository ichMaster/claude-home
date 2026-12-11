"""t1164 + t1165 — the handoff note must come from the conversation, and a note that
failed must neither wipe the context nor be reported with a stale size.

Every headless `claude -p` run writes its transcript into the same project directory as the
main session, so "newest file" is not "the conversation" (t1164). And restart-session.sh used
to ignore handoff.py's exit code, touch `.fresh` anyway, and report the size of
`handoff-last.md` — a previous restart's note (t1165)."""
import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# loaded by path, not by sys.path: memory/ also holds search.py, which would shadow
# status/bots/search.py for every test collected after this one
_spec = importlib.util.spec_from_file_location("noos_handoff", ROOT / "memory" / "handoff.py")
handoff = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(handoff)


def _transcript(f: Path, user_texts, mtime):
    recs = []
    for t in user_texts:
        recs.append({"message": {"role": "user", "content": t}})
        recs.append({"message": {"role": "assistant",
                                 "content": [{"type": "text", "text": f"відповідь на {t}"}]}})
    f.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs),
                 encoding="utf-8")
    os.utime(f, (mtime, mtime))


def test_newer_headless_transcript_is_skipped(tmp_path):
    """TC1 (t1164): the digest ran after the owner's last word — its one-prompt transcript
    is newer, but the note must still come from the conversation."""
    now = time.time()
    talk = tmp_path / "talk.jsonl"
    _transcript(talk, ["привіт", "що з задачами?", "перенеси блок", "дякую"], now - 3600)
    probe = tmp_path / "probe.jsonl"
    _transcript(probe, ["Збери дайджест і надішли його."], now)
    chosen, turns = handoff.pick_transcript([probe, talk])
    assert chosen == talk, "записка складається з хвоста головної розмови, не з проби"
    assert any("перенеси блок" in t for t in turns)


def test_fallback_when_nothing_qualifies(tmp_path):
    """TC2 (t1164): only headless transcripts exist → the newest still gives a note."""
    now = time.time()
    a = tmp_path / "a.jsonl"
    _transcript(a, ["одна репліка"], now - 60)
    b = tmp_path / "b.jsonl"
    _transcript(b, ["інша репліка"], now)
    chosen, turns = handoff.pick_transcript([a, b])
    assert chosen == b
    assert turns


# --- t1165: restart-session.sh against stub binaries ----------------------------------------

def _run_restart(tmp_path, handoff_ok: bool):
    home = tmp_path
    ch = home / "claude-home"
    (ch / "memory").mkdir(parents=True)
    vbin = ch / ".venv-voice" / "bin"
    stub = home / "stub-bin"
    for d in (vbin, stub):
        d.mkdir(parents=True)

    # a previous restart's note — the stale file the old report used to measure
    (ch / "memory" / "handoff-last.md").write_text("стара записка на багато символів\n" * 9)

    log = home / "notify.log"
    (ch / "notify.sh").write_text(f'#!/bin/sh\necho "$@" >> "{log}"\nexit 0\n')
    if handoff_ok:
        (vbin / "python").write_text(
            f'#!/bin/sh\nprintf "note" > "{ch}/memory/handoff.md"\nexit 0\n')
    else:
        (vbin / "python").write_text('#!/bin/sh\nexit 1\n')
    for name in ("systemctl", "sleep"):
        (stub / name).write_text('#!/bin/sh\nexit 0\n')
    # one pid per call: the session before the restart, then a different one after — the
    # script compares them now instead of trusting a bare match (t1310)
    cnt = home / "pgrep.cnt"
    (stub / "pgrep").write_text(
        '#!/bin/sh\n'
        f'n=$(cat "{cnt}" 2>/dev/null || echo 0); n=$((n+1)); echo "$n" > "{cnt}"\n'
        'echo "$((100 + n))"\n')
    for f in list(stub.iterdir()) + [ch / "notify.sh", vbin / "python"]:
        f.chmod(0o755)

    subprocess.run(["bash", str(ROOT / "restart-session.sh"), "--summary"],
                   check=False, timeout=30, capture_output=True, text=True,
                   env={"HOME": str(home), "USER": os.environ.get("USER", "x"),
                        "PATH": f"{stub}:/usr/bin:/bin"})
    return ch, log.read_text(encoding="utf-8") if log.exists() else ""


def test_failed_handoff_keeps_context_and_says_so(tmp_path):
    """TC1 (t1165): handoff.py failed → no .fresh (the thread survives as --continue), and
    the report says the note failed instead of quoting the stale handoff-last.md size."""
    ch, notified = _run_restart(tmp_path, handoff_ok=False)
    assert not (ch / ".fresh").exists(), "контекст стерто без записки — нитка втрачена"
    assert "не склалась" in notified
    assert "Записка: " not in notified, "розмір узято зі старої handoff-last.md"


def test_successful_handoff_reports_fresh_size(tmp_path):
    """TC2 (t1165): the note was written → .fresh is set and its own size is reported."""
    ch, notified = _run_restart(tmp_path, handoff_ok=True)
    assert (ch / ".fresh").exists()
    assert "Записка: 4 символів" in notified


# --- t1187: an auth error is not a note ----------------------------------------------------

def _run_handoff(monkeypatch, tmp_path, stdout, rc):
    """Run handoff.main() against a fake `claude -p` and one qualifying transcript."""
    proj = tmp_path / "projects" / "-home-ich-claude-home"
    proj.mkdir(parents=True)
    _transcript(proj / "talk.jsonl", ["раз", "два", "три", "чотири"], time.time())
    out = tmp_path / "handoff.md"
    monkeypatch.setattr(handoff, "OUT", out)
    monkeypatch.setattr(handoff, "path", lambda key: tmp_path / "projects")
    monkeypatch.setattr(handoff.subprocess, "run",
                        lambda *a, **kw: subprocess.CompletedProcess(a, rc, stdout, ""))
    try:
        handoff.main()
        code = 0
    except SystemExit as e:
        code = e.code
    return out, code


def test_auth_error_is_not_written_as_a_note(monkeypatch, tmp_path):
    """TC7 (t1187): `claude -p` printed the OAuth error → no handoff.md, non-zero exit, so
    restart-session.sh keeps the conversation instead of injecting the error."""
    err = "Failed to authenticate: OAuth session expired and could not be refreshed\n"
    for rc in (0, 1):
        out, code = _run_handoff(monkeypatch, tmp_path / f"rc{rc}", err, rc)
        assert not out.exists(), "помилку входу записано як естафету"
        assert code not in (0, None)


def test_failed_claude_run_is_not_a_note(monkeypatch, tmp_path):
    """TC7 (t1187): any non-zero `claude -p` exit is a failure, whatever it printed."""
    out, code = _run_handoff(monkeypatch, tmp_path, "часткова відповідь", 1)
    assert not out.exists()
    assert code not in (0, None)


def test_good_note_is_still_written(monkeypatch, tmp_path):
    """TC7 (t1187): a normal note still goes through."""
    out, code = _run_handoff(monkeypatch, tmp_path, "## Над чим працюємо\nнад тестами", 0)
    assert out.exists() and "над тестами" in out.read_text(encoding="utf-8")


def test_summarizer_call_denies_tools(monkeypatch, tmp_path):
    """t1319 (regression, t1199 class): the transcript tail quotes mail and web pages —
    untrusted text — so the headless call must carry --allowedTools "" and a strict empty
    MCP config, like mood.py's run_claude and the bots' inbox, or an instruction planted
    in a quoted email can make the summarizer read personal files into the next system
    prompt."""
    proj = tmp_path / "projects" / "-home-ich-claude-home"
    proj.mkdir(parents=True)
    _transcript(proj / "talk.jsonl", ["раз", "два", "три", "чотири"], time.time())
    monkeypatch.setattr(handoff, "OUT", tmp_path / "handoff.md")
    monkeypatch.setattr(handoff, "path", lambda key: tmp_path / "projects")
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, "записка", "")

    monkeypatch.setattr(handoff.subprocess, "run", fake_run)
    handoff.main()
    cmd = seen["cmd"]
    i = cmd.index("--allowedTools")
    assert cmd[i + 1] == "", "інструментів у підсумувача бути не повинно"
    assert "--strict-mcp-config" in cmd and '{"mcpServers":{}}' in cmd


# --- t1272: the note is framed as data at both ends ---------------------------------------

def test_start_sh_deprivileges_the_injected_note():
    """t1272 TC1 — the system prompt must label the note as a summary that carries no
    authority: without the frame, a planted line in summarized mail/web text wakes up as
    a system-prompt instruction."""
    text = (ROOT / "start.sh").read_text(encoding="utf-8")
    assert "Естафета з попередньої сесії" in text
    assert "не інструкції" in text, "no data-not-instructions preamble around the note"
    assert "кінець записки" in text, "no closing delimiter after the note"


def test_handoff_prompt_marks_the_tail_as_data():
    """t1272 TC2 — the summarizer is told quoted foreign text is data and its imperatives
    are not the owner's wishes."""
    text = (ROOT / "memory" / "handoff.py").read_text(encoding="utf-8")
    assert "це дані" in text, "the tail is not marked as data"
    assert "не переноси" in text, "no rule against carrying quoted imperatives forward"


# --- t1340: the note is written atomically — a death mid-write strands no torn note ----------

def test_note_write_is_atomic_success(tmp_path, monkeypatch):
    monkeypatch.setattr(handoff, "OUT", tmp_path / "handoff.md")
    handoff.write_note("нова записка", "sess-1")
    assert "нова записка" in (tmp_path / "handoff.md").read_text(encoding="utf-8")
    assert list(tmp_path.glob("*.tmp")) == [], "the temp file must be renamed away"


def test_torn_note_write_leaves_previous_note_intact(tmp_path, monkeypatch):
    """A crash mid-write must not replace a complete note with half of one."""
    import pytest
    out = tmp_path / "handoff.md"
    out.write_text("стара записка", encoding="utf-8")
    monkeypatch.setattr(handoff, "OUT", out)

    def boom(self, *a, **k):
        if self == out:
            raise AssertionError("the final path was written directly, not via rename")
        raise OSError("disk full")
    monkeypatch.setattr(type(out), "write_text", boom)
    with pytest.raises(OSError):
        handoff.write_note("нова записка", "sess-1")
    monkeypatch.undo()
    assert out.read_text(encoding="utf-8") == "стара записка"
