"""t1370 — a Deepgram failure must reach the Scribe fallback instead of killing the script.

dg_stt.sh died inside `txt=$(…)` on any Deepgram error body (and inside `resp=$(curl …)` on a
network failure), so the fallback documented as «a backup path in case Deepgram fails» ran
only when Deepgram had *succeeded* with an empty transcript. The script runs against a fake
$HOME with a stub curl and a stub el_stt.sh — nothing leaves the machine.
"""
import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

GOOD = ('{"results": {"channels": [{"alternatives": '
        '[{"transcript": "привіт від діпграма"}]}]}}')
ERROR = '{"err_code": "TOO_MANY_REQUESTS", "err_msg": "quota"}'


def _run(tmp_path, curl_body, curl_rc=0):
    home = tmp_path / "home"
    voice = home / "claude-home" / "voice"
    voice.mkdir(parents=True)
    shutil.copy2(ROOT / "voice" / "dg_stt.sh", voice / "dg_stt.sh")
    shutil.copy2(ROOT / "voice" / "envload.sh", voice / "envload.sh")
    (home / "claude-home" / ".env.voice").write_text(
        "DEEPGRAM_API_KEY=dummy\n", encoding="utf-8")
    (home / "claude-home" / ".venv-voice").symlink_to(ROOT / ".venv-voice")
    scribe = voice / "el_stt.sh"
    scribe.write_text("#!/usr/bin/env bash\necho 'скрайб підхопив'\n", encoding="utf-8")
    scribe.chmod(scribe.stat().st_mode | stat.S_IXUSR)

    bindir = tmp_path / "bin"
    bindir.mkdir()
    curl = bindir / "curl"
    curl.write_text("#!/usr/bin/env bash\ncat >/dev/null\n"
                    + (f"cat <<'EOF'\n{curl_body}\nEOF\n" if curl_body else "")
                    + f"exit {curl_rc}\n", encoding="utf-8")
    curl.chmod(curl.stat().st_mode | stat.S_IXUSR)

    audio = tmp_path / "a.oga"
    audio.write_bytes(b"xx")
    env = dict(os.environ, HOME=str(home), PATH=f"{bindir}:{os.environ['PATH']}")
    return subprocess.run(["bash", str(voice / "dg_stt.sh"), str(audio)],
                          capture_output=True, text=True, env=env, timeout=60)


def test_an_error_body_falls_back_to_scribe(tmp_path):
    """TC1 regression: a 429/5xx body used to kill the script before the fallback."""
    out = _run(tmp_path, ERROR)
    assert out.returncode == 0, out.stderr
    assert "скрайб підхопив" in out.stdout


def test_a_network_failure_falls_back_to_scribe(tmp_path):
    """TC2: curl itself failing is the same case."""
    out = _run(tmp_path, "", curl_rc=7)
    assert out.returncode == 0, out.stderr
    assert "скрайб підхопив" in out.stdout


def test_a_good_transcript_needs_no_fallback(tmp_path):
    """TC3: the happy path is unchanged."""
    out = _run(tmp_path, GOOD)
    assert out.returncode == 0, out.stderr
    assert "привіт від діпграма" in out.stdout
    assert "скрайб" not in out.stdout
