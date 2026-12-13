"""t1202 — notify.sh must refuse an unknown --flag instead of delivering it as the message
(the headless digest really sent voiced «--help» to the owner three mornings running).

The script runs against a fake $HOME: a copy of notify.sh, a fake .env.telegram and a stub
curl on PATH that logs its argv — so nothing real is ever sent, even while the test is red.
"""
import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fake_home(tmp_path):
    home = tmp_path / "home"
    ch = home / "claude-home"
    ch.mkdir(parents=True)
    shutil.copy2(ROOT / "notify.sh", ch / "notify.sh")
    # notify.sh reads .env.telegram through the shared literal loader (t1348)
    (ch / "voice").mkdir()
    shutil.copy2(ROOT / "voice" / "envload.sh", ch / "voice" / "envload.sh")
    (ch / ".env.telegram").write_text("TELEGRAM_BOT_TOKEN=test-token\nTELEGRAM_CHAT_ID=1\n")
    # the paragraph splitter needs the venv python; the rest of the helpers may be absent
    (ch / ".venv-voice").symlink_to(ROOT / ".venv-voice")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl_log = tmp_path / "curl.log"
    curl = bin_dir / "curl"
    curl.write_text("#!/usr/bin/env bash\n"
                    f"echo \"$@\" >> {curl_log}\n"
                    # t1309: the secret-bearing config arrives on stdin, log it apart
                    "for a in \"$@\"; do\n"
                    "  if [ \"$a\" = \"--config\" ] || [ \"$a\" = \"-K\" ]; then\n"
                    f"    echo \"CONFIG: $(cat)\" >> {curl_log}\n"
                    "  fi\n"
                    "done\n"
                    "echo 200\n")
    curl.chmod(curl.stat().st_mode | stat.S_IXUSR)
    return home, ch, bin_dir, curl_log


def run_notify(tmp_path, *args):
    home, ch, bin_dir, curl_log = fake_home(tmp_path)
    env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}")
    res = subprocess.run([str(ch / "notify.sh"), *args],
                         capture_output=True, text=True, env=env, timeout=60)
    sent = curl_log.read_text() if curl_log.exists() else ""
    return res, sent


def test_help_prints_usage_and_sends_nothing(tmp_path):
    """TC1: --help is a question about the tool, never a message to the owner."""
    res, sent = run_notify(tmp_path, "--help")
    assert res.returncode == 0
    assert "notify.sh" in res.stdout
    assert sent == ""


def test_unknown_flag_refused(tmp_path):
    """TC2: a typo'd flag fails loudly instead of going out mangled as text."""
    res, sent = run_notify(tmp_path, "--bogus", "привіт")
    assert res.returncode == 2
    assert "--bogus" in res.stderr
    assert sent == ""


def test_single_dash_text_still_sends(tmp_path):
    """TC3: a message starting with a single dash («-5 градусів») is text, not a flag."""
    res, sent = run_notify(tmp_path, "--no-voice", "--no-stamp", "-5 градусів надворі")
    assert res.returncode == 0
    assert "sendMessage" in sent


def test_double_dash_separator(tmp_path):
    """TC4: `--` ends the flags; what follows is literal text."""
    res, sent = run_notify(tmp_path, "--no-voice", "--no-stamp", "--", "--literal")
    assert res.returncode == 0
    assert "sendMessage" in sent


# --- t1303: .env.telegram is parsed literally, never sourced through the shell -------------

def run_notify_with_env(tmp_path, env_text, *args):
    """Same harness as run_notify, but with a caller-written .env.telegram."""
    home, ch, bin_dir, curl_log = fake_home(tmp_path)
    (ch / ".env.telegram").write_text(env_text, encoding="utf-8")
    env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}")
    res = subprocess.run([str(ch / "notify.sh"), *args],
                         capture_output=True, text=True, env=env, timeout=60)
    sent = curl_log.read_text() if curl_log.exists() else ""
    return res, sent


def test_a_malformed_env_line_does_not_silence_the_channel(tmp_path):
    """TC1+TC3: the 2026-10-30 shape — literal angle brackets — costs that line only."""
    res, sent = run_notify_with_env(
        tmp_path,
        "TELEGRAM_BOT_TOKEN=test-token\nBROKEN=<кутові дужки>\nTELEGRAM_CHAT_ID=1\n",
        "--no-voice", "--no-stamp", "привіт")
    assert res.returncode == 0, res.stderr
    assert "sendMessage" in sent
    assert "test-token" in sent          # TC3: the valid lines still exported


def test_an_env_value_is_never_executed(tmp_path):
    """TC2: a $(…) in a value is data, not a command."""
    marker = tmp_path / "pwned"
    res, sent = run_notify_with_env(
        tmp_path,
        f"TELEGRAM_BOT_TOKEN=test-token\nEVIL=$(touch {marker})\nTELEGRAM_CHAT_ID=1\n",
        "--no-voice", "--no-stamp", "привіт")
    assert not marker.exists()
    assert res.returncode == 0, res.stderr
    assert "sendMessage" in sent


# --- t1309: the bot token never sits in curl's argv ------------------------------------------

def test_token_is_not_in_curl_argv(tmp_path):
    """TC1: the send still works, but the token travels in the --config stdin — argv is
    world-readable through /proc on every box without hidepid."""
    res, sent = run_notify(tmp_path, "--no-voice", "--no-stamp", "привіт")
    assert res.returncode == 0, res.stderr
    argv = [l for l in sent.splitlines() if not l.startswith("CONFIG: ")]
    cfg = [l for l in sent.splitlines() if l.startswith("CONFIG: ")]
    assert argv, "curl не викликався"
    assert all("test-token" not in l for l in argv), "токен видно в argv curl"
    assert any("test-token" in l and "sendMessage" in l for l in cfg), \
        "токен не доїхав через --config"


# --- t1348: a quoted env value is unwrapped, matching voice/envload.sh ------------------------
# The shared loader (commands.sh, the voice scripts) strips one pair of surrounding quotes —
# the shape sourcing used to accept. notify.sh's inline parser kept them, so a quoted token
# made the curl URL bot"…" → 404 on every delivery, with notify.sh itself being the alerting
# channel, so nothing reported it.

def test_a_quoted_env_value_is_unwrapped(tmp_path):
    """TC1 — the regression: quotes around the token/chat_id must not reach the request."""
    res, sent = run_notify_with_env(
        tmp_path,
        'TELEGRAM_BOT_TOKEN="test-token"\nTELEGRAM_CHAT_ID="1"\n',
        "--no-voice", "--no-stamp", "привіт")
    assert res.returncode == 0, res.stderr
    assert any("bottest-token/" in l for l in sent.splitlines() if l.startswith("CONFIG: ")), \
        "лапки з токена дійшли до curl"
    assert '"test-token"' not in sent


def test_an_unmatched_quote_is_kept_verbatim(tmp_path):
    """TC3 — edge: only one *matching surrounding* pair is stripped, like envload.sh."""
    res, sent = run_notify_with_env(
        tmp_path,
        'TELEGRAM_BOT_TOKEN=test-token\nODD="відкрита\nTELEGRAM_CHAT_ID=1\n',
        "--no-voice", "--no-stamp", "привіт")
    assert res.returncode == 0, res.stderr
    assert "sendMessage" in sent
