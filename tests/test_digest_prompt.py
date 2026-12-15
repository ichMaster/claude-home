"""t1260 — what the digest collects and which sections it writes come from the config, so a
source can be muted in config.local.json instead of by editing a committed prompt.

The pure renderer is tested with explicit arguments; the last test runs the real script with
`claude` stubbed and checks the prompt against whatever the live config resolves to.
"""
import importlib.util
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location(
    "digest_prompt", ROOT / "status" / "tools" / "digest_prompt.py")
dp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dp)

TEMPLATE = ("Build the {{ЧАСТИНА}} digest.\n"
            "1. Status: `./status/run.sh {{СТАТУС}}`\n"
            "4. Sections: {{РОЗДІЛИ}}.\n")


def test_probes_and_part_are_substituted():
    """TC1."""
    out = dp.render(TEMPLATE, "ранковий", ["weather", "host"], ["Погода"])
    assert "Build the ранковий digest" in out
    assert "./status/run.sh weather host`" in out


def test_muted_sections_do_not_appear():
    """TC2: the point of the task — Світло and Тривоги gone, order kept."""
    out = dp.render(TEMPLATE, "вечірній",
                    ["weather", "host", "services", "tasks", "cal"],
                    ["Погода", "Сервер", "Пошта", "Новини"])
    assert "Sections: Погода / Сервер / Пошта / Новини." in out
    assert "Світло" not in out and "Тривоги" not in out
    assert "loe" not in out and "alarm" not in out


def test_broken_lists_fall_back_to_the_default():
    """TC3: no probes would collect nothing and read as a quiet day."""
    for bad in ([], None, "loe", {}, ["", " "]):
        out = dp.render(TEMPLATE, "ранковий", bad, bad)
        assert " ".join(dp.DEFAULT_PROBES) in out
        assert " / ".join(dp.DEFAULT_SECTIONS) in out


def test_a_template_without_placeholders_survives():
    """TC4."""
    assert dp.render("plain text", "ранковий", ["host"], ["Сервер"]) == "plain text"


def test_the_script_hands_the_configured_probes_to_the_model(tmp_path):
    """TC5: end to end — a config.local.json mute must really reach the prompt, and the
    t1203 part-of-day behaviour must still hold."""
    from noosconf import conf
    probes = dp.resolve(conf("digest.probes", None), dp.DEFAULT_PROBES)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    out = tmp_path / "prompt.txt"
    stub = bin_dir / "claude"
    stub.write_text("#!/usr/bin/env bash\n" f"printf '%s' \"$2\" > {out}\n")
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", NOOS_DIGEST_HOUR="20")
    res = subprocess.run(["bash", str(ROOT / "status" / "digest-headless.sh")],
                         capture_output=True, text=True, env=env, timeout=120)
    assert res.returncode == 0, res.stderr
    prompt = out.read_text()
    assert f"./status/run.sh {' '.join(probes)}`" in prompt
    assert "Build the вечірній digest" in prompt


# --- t1361 one message for the whole digest -----------------------------------------

PROMPT = (ROOT / "status" / "digest-prompt.md").read_text(encoding="utf-8")


def test_the_prompt_asks_for_one_message_not_one_per_section():
    """TC1 regression: nine messages twice a day were the largest source of chat traffic."""
    assert "as **one message**" in PROMPT
    assert "its own message with its own voice" not in PROMPT
    assert PROMPT.count("./notify.sh --voice-text") >= 1


def test_the_news_section_still_goes_to_its_own_bot():
    """TC2: merging the main chat must not swallow the section that lives elsewhere."""
    assert "./notify.sh --bot news --no-voice" in PROMPT
    assert "--bot news --voice-profile news" in PROMPT


def test_the_main_chat_digest_forbids_audio_tags():
    """TC3: HAL-UA runs on eleven_multilingual_v2, which reads `[пауза]` out as a word."""
    assert "No audio tags here" in PROMPT
