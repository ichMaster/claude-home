"""t1294 — send.sh must not report success while sending nothing.

A crashed or unparseable probe pipeline used to leave `body` empty, notify.sh was still
called with an empty text and kept exit 0, so the weather timers logged SUCCESS with no
message sent; the --split branch ended in an unconditional `exit 0` on top. The script runs
against a fake $HOME: a copy of send.sh, a stub venv python, a scenario-controlled run.sh and
a notify.sh that logs its argv — nothing real is ever sent, even while the test is red.
"""
import os
import stat
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

OK_RUN = """#!/usr/bin/env bash
echo '[{"id":"'"$1"'","severity":"info","text":"проба '"$1"' жива"}]'
"""


def fake_home(tmp_path, run_body, notify_rc=0):
    home = tmp_path / "home"
    ch = home / "claude-home"
    (ch / "status").mkdir(parents=True)
    shutil.copy2(ROOT / "status" / "send.sh", ch / "status" / "send.sh")

    vbin = ch / ".venv-voice" / "bin"
    vbin.mkdir(parents=True)
    py = vbin / "python"
    py.write_text(f"#!/usr/bin/env bash\nexec {sys.executable} \"$@\"\n")
    py.chmod(py.stat().st_mode | stat.S_IXUSR)

    run = ch / "status" / "run.sh"
    run.write_text(run_body)
    run.chmod(run.stat().st_mode | stat.S_IXUSR)

    log = tmp_path / "notify.log"
    notify = ch / "notify.sh"
    notify.write_text("#!/usr/bin/env bash\n" f"echo \"$@\" >> {log}\n" f"exit {notify_rc}\n")
    notify.chmod(notify.stat().st_mode | stat.S_IXUSR)
    return home, ch, log


def run_send(tmp_path, run_body, args, notify_rc=0):
    home, ch, log = fake_home(tmp_path, run_body, notify_rc)
    env = dict(os.environ, HOME=str(home))
    res = subprocess.run([str(ch / "status" / "send.sh"), *args],
                         capture_output=True, text=True, env=env, timeout=60)
    sent = log.read_text() if log.exists() else ""
    return res, sent


def test_unparseable_pipeline_warns_and_fails(tmp_path):
    """TC1: garbage from run.sh is a reported failure, never a silent SUCCESS."""
    res, sent = run_send(tmp_path, "#!/usr/bin/env bash\necho 'Traceback (most recent)'\n",
                         ["weather"])
    assert res.returncode == 1
    assert "⚠️" in sent


def test_dead_run_sh_warns_and_fails(tmp_path):
    """TC2: run.sh dying with no output is a reported failure."""
    res, sent = run_send(tmp_path, "#!/usr/bin/env bash\nexit 3\n", ["weather"])
    assert res.returncode == 1
    assert "⚠️" in sent


def test_healthy_probes_are_sent(tmp_path):
    """TC3: the happy path still sends one voiced message, exit 0."""
    res, sent = run_send(tmp_path, OK_RUN, ["--title", "Стан", "weather"])
    assert res.returncode == 0
    assert "проба weather жива" in sent
    assert "--voice" in sent


def test_split_reports_the_dead_probe_and_fails(tmp_path):
    """TC4: --split sends the healthy probe, warns about the dead one, exits non-zero
    (the old branch ended in an unconditional `exit 0`)."""
    body = """#!/usr/bin/env bash
if [ "$1" = alarm ]; then exit 3; fi
echo '[{"id":"'"$1"'","severity":"info","text":"проба '"$1"' жива"}]'
"""
    res, sent = run_send(tmp_path, body, ["--split", "loe", "alarm"])
    assert res.returncode == 1
    assert "проба loe жива" in sent
    assert "⚠️" in sent


def test_split_propagates_a_failed_notify(tmp_path):
    """TC5: a notify.sh failure in --split is not masked by exit 0."""
    res, sent = run_send(tmp_path, OK_RUN, ["--split", "loe"], notify_rc=1)
    assert res.returncode == 1
    assert "проба loe жива" in sent
