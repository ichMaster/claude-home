"""t1345 — commands.sh must parse .env.telegram literally, never source it as shell code.

The t1303/t1339 class: a $(…) value in the secrets file executed with the owner's
privileges, and a malformed line (the 2026-10-30 `TOKEN=<id>` incident shape) aborted the
script under set -e, so the bot menu was never (re)registered.
"""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "telegram" / "commands.sh"


def load_env_and_report(tmp_path, cfg_text, probe_vars):
    """Run commands.sh's env-loading line against a crafted file, echo the probes."""
    cfg = tmp_path / ".env.telegram"
    cfg.write_text(cfg_text, encoding="utf-8")
    # extract the loader line(s) commands.sh really uses, so the test pins the script
    lines = [ln for ln in SCRIPT.read_text().splitlines() if "env.telegram" in ln]
    assert lines, "commands.sh no longer mentions .env.telegram — did it change shape?"
    loader = "\n".join(lines).replace('"$HOME/claude-home/.env.telegram"', f'"{cfg}"')
    script = ("set -euo pipefail\n" + loader + "\n"
              + "".join(f'echo "{v}=${{{v}:-}}"\n' for v in probe_vars))
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                          cwd=tmp_path)


def test_command_substitution_is_data_not_code(tmp_path):
    """TC1 — a $() value must never execute with the owner's privileges."""
    out = load_env_and_report(tmp_path, "PWN=$(touch pwned)\nTELEGRAM_BOT_TOKEN=tok\n",
                              ["TELEGRAM_BOT_TOKEN"])
    assert out.returncode == 0, out.stderr
    assert not (tmp_path / "pwned").exists(), "the value executed as a command"
    assert "TELEGRAM_BOT_TOKEN=tok" in out.stdout


def test_malformed_line_costs_the_line_not_the_run(tmp_path):
    """TC2 — the 2026-10-30 angle-bracket shape must not abort menu registration."""
    out = load_env_and_report(
        tmp_path, "TELEGRAM_BOT_TOKEN=<id>\nTELEGRAM_CHAT_ID=42\n", ["TELEGRAM_CHAT_ID"])
    assert out.returncode == 0, out.stderr
    assert "TELEGRAM_CHAT_ID=42" in out.stdout


def test_env_file_is_never_sourced():
    """TC3 — the regression pin: the secrets file is data, not code."""
    text = SCRIPT.read_text()
    assert ". \"$HOME/claude-home/.env.telegram\"" not in text \
        and "source " not in text, ".env.telegram є кодом, а має бути даними"


def test_script_parses():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)
