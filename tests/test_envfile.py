"""t1355/t1356 — one literal .env loader for Python callers, mirroring voice/envload.sh.

digest.py parsed .env.telegram with a raw split("=", 1): a quoted token (a shape t1348
declared tolerated) built a bot"…" URL, Telegram 404'd, curl without --fail exited 0 and the
script printed «надіслано» — the voice half of the digest vanished silently. inbox.py had
its own copy that dropped `export `-prefixed lines envload.sh accepts (t1356)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "status" / "tools"))

import envfile                                                          # noqa: E402


def test_surrounding_quotes_are_unwrapped(tmp_path):
    """TC1 — the regression: a quoted token reached the URL with its quotes."""
    f = tmp_path / ".env"
    f.write_text('TELEGRAM_BOT_TOKEN="123:AAtoken"\n'
                 "TELEGRAM_CHAT_ID='42'\n", encoding="utf-8")
    env = envfile.load(f)
    assert env["TELEGRAM_BOT_TOKEN"] == "123:AAtoken"
    assert env["TELEGRAM_CHAT_ID"] == "42"


def test_export_prefix_dollar_values_and_junk_lines(tmp_path):
    """TC2 — the shapes envload.sh tolerates, and the ones it skips."""
    f = tmp_path / ".env"
    f.write_text("export TELEGRAM_BOT_TOKEN_ZIRKA=abc\n"
                 "# a comment\n"
                 "PAYLOAD=$(rm -rf /)\n"
                 "bad key=1\n"
                 "no_equals_line\n", encoding="utf-8")
    env = envfile.load(f)
    assert env["TELEGRAM_BOT_TOKEN_ZIRKA"] == "abc"
    assert env["PAYLOAD"] == "$(rm -rf /)", "a value is data, never code"
    assert "bad key" not in env and "bad" not in env
    assert envfile.load(tmp_path / "missing") == {}


def test_digest_uses_the_loader_and_checks_the_send():
    """TC3 — digest.py must not keep a naive parser of its own, must not subscript the
    env dict blind, and must not report an unchecked curl as sent."""
    src = (ROOT / "status" / "digest.py").read_text(encoding="utf-8")
    assert "envfile.load" in src
    assert 'split("=", 1)' not in src
    assert "env['TELEGRAM_BOT_TOKEN']" not in src and 'env["TELEGRAM_BOT_TOKEN"]' not in src
    assert "--fail" in src
