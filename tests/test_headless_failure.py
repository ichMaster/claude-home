"""t1316 — a failed headless digest/youtube/social run is a reported failure, not a message
that silently never arrives (same class as changes-send.sh t1234 and send.sh t1294; the
code-review runner has carried this guard since t1142).

Each script runs against a fake $HOME: a copy of the script, a stub venv python, a stub
prompt builder and a stub notify.sh that logs its argv. The `claude` binary is stubbed on
PATH with a controlled exit code — nothing real is called, nothing is sent.
"""
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PROMPT_OK = "print('digest prompt')\n"


def executable(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def fake_home(tmp_path, script, prompt_body=PROMPT_OK):
    home = tmp_path / "home"
    ch = home / "claude-home"
    (ch / "status" / "tools").mkdir(parents=True)
    shutil.copy2(ROOT / "status" / script, ch / "status" / script)
    (ch / "status" / "tools" / "claude-auth.sh").write_text("")
    (ch / "status" / "youtube-prompt.md").write_text("youtube prompt\n")
    (ch / "status" / "social-prompt.md").write_text("social prompt\n")
    (ch / "status" / "tools" / "digest_prompt.py").write_text(prompt_body)

    vbin = ch / ".venv-voice" / "bin"
    vbin.mkdir(parents=True)
    executable(vbin / "python", f"#!/usr/bin/env bash\nexec {sys.executable} \"$@\"\n")

    log = tmp_path / "notify.log"
    executable(ch / "notify.sh", "#!/usr/bin/env bash\n" f"echo \"$@\" >> {log}\n")
    return home, ch, log


def run_script(tmp_path, script, claude_exit, *args, prompt_body=PROMPT_OK):
    home, ch, log = fake_home(tmp_path, script, prompt_body)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    executable(bin_dir / "claude", f"#!/usr/bin/env bash\nexit {claude_exit}\n")
    env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}")
    res = subprocess.run(["bash", str(ch / "status" / script), *args],
                         capture_output=True, text=True, env=env, timeout=60)
    sent = log.read_text() if log.exists() else ""
    return res, sent


def run_script_term(tmp_path, script, *args):
    """t1317: start the script with a sleeping claude stub in its own process group,
    then SIGTERM the whole group — what systemd does to the cgroup on TimeoutStartSec."""
    import signal
    import time

    home, ch, log = fake_home(tmp_path, script)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "claude-started"
    executable(bin_dir / "claude",
               f"#!/usr/bin/env bash\ntouch {marker}\nsleep 60\n")
    env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}")
    proc = subprocess.Popen(["bash", str(ch / "status" / script), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=env, start_new_session=True)
    try:
        deadline = time.monotonic() + 30
        while not marker.exists():
            assert time.monotonic() < deadline, "claude stub never started"
            assert proc.poll() is None, "script died before claude started"
            time.sleep(0.05)
        time.sleep(0.2)  # let the script reach its wait
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=10)
    sent = log.read_text() if log.exists() else ""
    return proc, sent


def test_failed_digest_session_notifies_and_fails(tmp_path):
    """t1316 TC1 (regression): a claude -p that dies must produce a ⚠️ notice, not silence."""
    res, sent = run_script(tmp_path, "digest-headless.sh", 7, "вечірній")
    assert res.returncode != 0
    assert "⚠️" in sent and "7" in sent


def test_successful_digest_session_stays_quiet(tmp_path):
    """t1316 TC2: exit 0 sends no failure notice and exits 0."""
    res, sent = run_script(tmp_path, "digest-headless.sh", 0, "вечірній")
    assert res.returncode == 0
    assert sent == ""


def test_failed_prompt_build_notifies(tmp_path):
    """t1316 TC3: a crashed digest_prompt.py is a reported failure, not a bare exit 1."""
    res, sent = run_script(tmp_path, "digest-headless.sh", 0, "вечірній",
                           prompt_body="import sys; sys.exit(2)\n")
    assert res.returncode != 0
    assert "⚠️" in sent


def test_failed_youtube_session_notifies_and_fails(tmp_path):
    """t1316 TC4a: youtube-headless.sh shares the guard."""
    res, sent = run_script(tmp_path, "youtube-headless.sh", 5)
    assert res.returncode != 0
    assert "⚠️" in sent


def test_failed_social_session_notifies_and_fails(tmp_path):
    """t1316 TC4b: social-headless.sh shares the guard."""
    res, sent = run_script(tmp_path, "social-headless.sh", 5)
    assert res.returncode != 0
    assert "⚠️" in sent


def test_digest_term_kill_notifies(tmp_path):
    """t1317 TC1 (regression): the unit's timeout kill — SIGTERM to the whole process
    group — must still produce a ⚠️ notice, not a silent death before the guard."""
    proc, sent = run_script_term(tmp_path, "digest-headless.sh", "вечірній")
    assert proc.returncode != 0
    assert "⚠️" in sent


def test_youtube_term_kill_notifies(tmp_path):
    """t1317 TC2a: youtube-headless.sh shares the trap."""
    proc, sent = run_script_term(tmp_path, "youtube-headless.sh")
    assert proc.returncode != 0
    assert "⚠️" in sent


def test_social_term_kill_notifies(tmp_path):
    """t1317 TC2b: social-headless.sh shares the trap."""
    proc, sent = run_script_term(tmp_path, "social-headless.sh")
    assert proc.returncode != 0
    assert "⚠️" in sent


def test_codereview_term_kill_notifies(tmp_path):
    """t1335 (regression): the nightly review's unit timeout kill must notify too —
    the other three headless scripts got the trap in t1317, this one was missed."""
    proc, sent = run_script_term(tmp_path, "code-review-headless.sh")
    assert proc.returncode != 0
    assert "⚠️" in sent


def test_failed_codereview_session_notifies_and_fails(tmp_path):
    """t1335 TC2 (kept behaviour): a dead session with no report notifies and exits 1."""
    res, sent = run_script(tmp_path, "code-review-headless.sh", 7)
    assert res.returncode != 0
    assert "не записало звіт" in sent
