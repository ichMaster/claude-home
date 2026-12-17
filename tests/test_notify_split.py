"""t1369 — a failed paragraph splitter must not turn into a silent exit 0.

The splitter runs in process substitution, whose exit status `set -e` cannot see: with the
venv python unrunnable, `parts` stayed empty, nothing was sent, and notify.sh still exited 0 —
so watch.py recorded the undelivered warn as sent and silenced it forever (the t1128 class).
Same harness as test_notify_flags: fake $HOME, stub curl on PATH, nothing leaves the machine.
"""
import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fake_home(tmp_path, venv="real"):
    home = tmp_path / "home"
    ch = home / "claude-home"
    ch.mkdir(parents=True)
    shutil.copy2(ROOT / "notify.sh", ch / "notify.sh")
    (ch / "voice").mkdir()
    shutil.copy2(ROOT / "voice" / "envload.sh", ch / "voice" / "envload.sh")
    (ch / ".env.telegram").write_text("TELEGRAM_BOT_TOKEN=test-token\nTELEGRAM_CHAT_ID=1\n")
    if venv == "real":
        (ch / ".venv-voice").symlink_to(ROOT / ".venv-voice")
    else:
        # a venv being rebuilt: the interpreter path exists but cannot run
        py = ch / ".venv-voice" / "bin" / "python"
        py.parent.mkdir(parents=True)
        py.write_text("#!/usr/bin/env bash\nexit 127\n")
        py.chmod(py.stat().st_mode | stat.S_IXUSR)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl_log = tmp_path / "curl.log"
    curl = bin_dir / "curl"
    curl.write_text("#!/usr/bin/env bash\n"
                    f"echo \"$@\" >> {curl_log}\n"
                    "for a in \"$@\"; do\n"
                    "  if [ \"$a\" = \"--config\" ] || [ \"$a\" = \"-K\" ]; then\n"
                    f"    echo \"CONFIG: $(cat)\" >> {curl_log}\n"
                    "  fi\n"
                    "done\n"
                    "echo 200\n")
    curl.chmod(curl.stat().st_mode | stat.S_IXUSR)
    return home, ch, bin_dir, curl_log


def run_notify(tmp_path, venv, *args):
    home, ch, bin_dir, curl_log = fake_home(tmp_path, venv)
    env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}")
    res = subprocess.run([str(ch / "notify.sh"), *args],
                         capture_output=True, text=True, env=env, timeout=60)
    sent = curl_log.read_text() if curl_log.exists() else ""
    return res, sent


def test_a_dead_splitter_still_sends_the_text(tmp_path):
    """TC1 regression: the message goes out whole instead of vanishing with exit 0."""
    res, sent = run_notify(tmp_path, "broken", "--no-voice", "--no-stamp", "привіт")
    assert "sendMessage" in sent, "текст не дійшов до curl"
    assert res.returncode == 0, res.stderr


def test_a_dead_python_on_the_voiced_path_keeps_exit_0(tmp_path):
    """t1374 TC1 regression: watch.py sends its warns voiced (no --no-voice). With the venv
    python broken, the text part is delivered and then the spoken-text scrubber used to kill
    the script under set -e with exit 127 — so watch.py refused to persist state and re-sent
    the same warn every 15 minutes. Delivered text means exit 0, whatever the voice did."""
    res, sent = run_notify(tmp_path, "broken", "--no-stamp", "привіт")
    assert "sendMessage" in sent, "текст не дійшов до curl"
    assert res.returncode == 0, f"rc={res.returncode}\n{res.stderr}"


def test_a_long_text_is_still_split(tmp_path):
    """TC2: the splitter path is unchanged — over 4096 characters means several parts."""
    text = "\n\n".join("абзац " * 100 for _ in range(10))     # ~7k characters
    res, sent = run_notify(tmp_path, "real", "--no-voice", "--no-stamp", text)
    assert res.returncode == 0, res.stderr
    calls = [l for l in sent.splitlines() if "sendMessage" in l and l.startswith("CONFIG: ")]
    assert len(calls) >= 2, "довгий текст пішов одним шматком"
