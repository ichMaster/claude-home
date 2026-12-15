"""t1363 — a scheduled restart that works says nothing.

Two of the day's notifications reported the 05:00 restart going exactly as planned. A
restart the owner asked for still reports; a failure always reports.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from test_restart_session import run_script as _run  # noqa: E402  — the same stub harness


def run(tmp_path, *, scheduled, systemctl_rc=0, pgrep_pids="111 222"):
    return _run(tmp_path, "--fresh", systemctl_rc=systemctl_rc, pgrep_pids=pgrep_pids,
                env_extra={"NOOS_RESTART_SCHEDULED": "1"} if scheduled else {})


def test_a_scheduled_restart_that_works_is_silent(tmp_path):
    """TC1 regression: neither the warning nor the success notice."""
    proc, log, _ = run(tmp_path, scheduled=True)
    assert log.strip() == "", log
    assert proc.returncode == 0


def test_a_scheduled_restart_that_fails_still_speaks(tmp_path):
    """TC2: silence must never hide a broken restart."""
    proc, log, _ = run(tmp_path, scheduled=True, systemctl_rc=1)
    assert "не вдався" in log, log
    assert proc.returncode != 0


def test_a_scheduled_restart_whose_process_dies_still_speaks(tmp_path):
    """TC2: the other failure path — systemctl is happy, the session is not."""
    proc, log, _ = run(tmp_path, scheduled=True, pgrep_pids="111 111")
    assert "не вдався" in log, log
    assert proc.returncode != 0


def test_a_hand_run_restart_reports_as_before(tmp_path):
    """TC3: he is waiting for this one."""
    proc, log, _ = run(tmp_path, scheduled=False)
    assert "Перезапускаюсь" in log, log
    assert "перезапущена" in log, log


def test_only_the_nightly_unit_sets_the_flag():
    """TC4: the hand-run entry points must not inherit silence."""
    unit = (Path.home() / ".config" / "systemd" / "user"
            / "noos-nightly-restart.service")
    if unit.exists():
        assert "NOOS_RESTART_SCHEDULED=1" in unit.read_text(encoding="utf-8")
    for name in ("restart.sh", "restart-continue.sh", "restart-clean.sh"):
        assert "NOOS_RESTART_SCHEDULED" not in (ROOT / name).read_text(encoding="utf-8")
