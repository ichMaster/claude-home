"""t1042 — every curl in the voice scripts must carry a time bound: a stalled API
connection otherwise hangs notify.sh and with it every oneshot timer that speaks."""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ["voice/el_say.sh", "voice/dg_stt.sh", "voice/el_stt.sh"]


def curl_commands(text):
    """Each curl command as one logical line (backslash continuations joined)."""
    joined = text.replace("\\\n", " ")
    return [ln for ln in joined.splitlines() if re.search(r"(^|[=$(\s])curl\s", ln)]


@pytest.mark.parametrize("script", SCRIPTS)
def test_curl_has_max_time(script):
    cmds = curl_commands((ROOT / script).read_text())
    assert cmds, f"{script}: no curl found — did the script change shape?"
    for cmd in cmds:
        assert re.search(r"(--max-time|\s-m\s)", cmd), f"{script}: curl without --max-time: {cmd}"


@pytest.mark.parametrize("script", SCRIPTS)
def test_script_parses(script):
    subprocess.run(["bash", "-n", str(ROOT / script)], check=True)


# --- t1297: the default Deepgram model must be nova-3, never the banned nova-2 ---

def resolved_default_model():
    """Resolve dg_stt.sh's model expression exactly as bash would, with no
    third argument and no DEEPGRAM_MODEL in the environment."""
    text = (ROOT / "voice/dg_stt.sh").read_text()
    m = re.search(r'model="([^"]+)"', text)
    assert m, "dg_stt.sh: model assignment not found — did the script change shape?"
    out = subprocess.run(
        ["bash", "-c", f'unset DEEPGRAM_MODEL; model="{m.group(1)}"; echo "$model"'],
        capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()


def test_dg_stt_defaults_to_nova3():
    """TC1: with no argument and no env override, the model is nova-3."""
    assert resolved_default_model() == "nova-3"


def test_dg_stt_never_falls_back_to_nova2():
    """TC2: the banned model must not appear as a fallback anywhere."""
    assert "nova-2" not in (ROOT / "voice/dg_stt.sh").read_text()


# --- t1309: API keys never sit in curl's argv -------------------------------------------------

@pytest.mark.parametrize("script", SCRIPTS)
def test_no_secret_in_curl_argv(script):
    """The key goes through `--config -` on stdin; a `-H` with the key, or a key variable
    anywhere in the command line, is visible in /proc for the whole call."""
    for cmd in curl_commands((ROOT / script).read_text()):
        head = cmd.split("<<<")[0]      # the here-string is stdin, not argv
        assert not re.search(r"(ELEVENLABS_API_KEY|DEEPGRAM_API_KEY)", head), \
            f"{script}: ключ в argv curl: {head}"
