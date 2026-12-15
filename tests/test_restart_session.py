"""t1310 — restart-session.sh must not report success from a check that cannot tell the
old session from a new one: a failed `systemctl restart` (or a survivor matching the bare
pgrep) used to send «Сесія перезапущена» and leave `.fresh` armed for the next unattended
start, which would then drop the whole conversation against a stale handoff note."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_script(tmp_path, mode, systemctl_rc, pgrep_pids, seed_handoff=False,
               env_extra=None):
    """Drive the real script with HOME in tmp and stubbed systemctl/pgrep/sleep on PATH."""
    home = tmp_path
    ch = home / "claude-home"
    lbin = home / "bin"
    vbin = ch / ".venv-voice" / "bin"
    for d in (ch, lbin, vbin, ch / "memory"):
        d.mkdir(parents=True, exist_ok=True)
    log = home / "notify.log"
    (ch / "notify.sh").write_text(
        "#!/bin/sh\n"
        f'printf \'%s\\n\' "$*" >> "{log}"\n')
    (vbin / "python").write_text("#!/bin/sh\necho '25 фактів'\n")
    (lbin / "systemctl").write_text(
        "#!/bin/sh\n"
        f"exit {systemctl_rc}\n")
    cnt = home / "pgrep.cnt"
    # one pid per call, from PGREP_PIDS: the first call sees the session before the
    # restart, the second the one after; an empty slot means no process matched
    (lbin / "pgrep").write_text(
        "#!/bin/sh\n"
        f'n=$(cat "{cnt}" 2>/dev/null || echo 0); n=$((n+1)); echo "$n" > "{cnt}"\n'
        f'pid=$(echo "$PGREP_PIDS" | cut -d" " -f"$n")\n'
        '[ -n "$pid" ] || exit 1\n'
        'echo "$pid"\n')
    (lbin / "sleep").write_text("#!/bin/sh\nexit 0\n")
    for f in (ch / "notify.sh", vbin / "python",
              lbin / "systemctl", lbin / "pgrep", lbin / "sleep"):
        f.chmod(0o755)
    if seed_handoff:
        (ch / "memory" / "handoff.md").write_text("застаріла записка\n", encoding="utf-8")

    proc = subprocess.run(
        ["bash", str(ROOT / "restart-session.sh"), mode],
        capture_output=True, text=True, timeout=30,
        env={"HOME": str(home), "USER": "tester",
             "PGREP_PIDS": pgrep_pids,
             "PATH": f"{lbin}:{os.environ.get('PATH', '/usr/bin:/bin')}",
             **(env_extra or {})})
    return proc, (log.read_text(encoding="utf-8") if log.exists() else ""), ch


def test_failed_systemctl_is_reported_and_disarms_fresh(tmp_path):
    """TC1 — restart returns non-zero: no success message, .fresh removed."""
    proc, log, ch = run_script(tmp_path, "--fresh", systemctl_rc=1, pgrep_pids="111 111")
    assert "не вдався" in log, log
    assert "перезапущена" not in log, "a failed restart must never read as success"
    assert not (ch / ".fresh").exists(), \
        ".fresh must be disarmed, or the next crash-start drops the conversation"
    assert proc.returncode != 0


def test_surviving_old_session_is_not_success(tmp_path):
    """TC2 — systemctl exits 0 but the pid never changed: the old session survived."""
    proc, log, ch = run_script(tmp_path, "--fresh", systemctl_rc=0, pgrep_pids="111 111")
    assert "не вдався" in log, log
    assert "перезапущена" not in log, \
        "bare pgrep matched the never-restarted process as success"
    assert not (ch / ".fresh").exists()


def test_a_changed_pid_is_reported_as_success(tmp_path):
    """TC3 — the pid changed across the restart: the usual success notice goes out."""
    _, log, _ = run_script(tmp_path, "--continue", systemctl_rc=0, pgrep_pids="111 222")
    assert "перезапущена" in log, log
    assert "не вдався" not in log


def test_restart_session_sh_parses():
    subprocess.run(["bash", "-n", str(ROOT / "restart-session.sh")], check=True)


# --- t1340: a stranded handoff note must not survive into a later restart --------------------

def test_failed_restart_clears_the_handoff_note(tmp_path):
    """TC1 — the note was built for a restart that did not happen; the conversation it
    summarizes is still live, so keeping the file arms a stale «Естафета» for the next
    unattended start (start.sh injects any handoff.md unconditionally)."""
    _, _, ch = run_script(tmp_path, "--summary", systemctl_rc=1, pgrep_pids="111 111",
                          seed_handoff=True)
    assert not (ch / "memory" / "handoff.md").exists()


def test_fresh_restart_clears_a_stale_note(tmp_path):
    """TC2 — a clean slate must be clean: only --summary writes a note, for its own
    immediately-following restart; one found here is a stranded leftover."""
    _, _, ch = run_script(tmp_path, "--fresh", systemctl_rc=0, pgrep_pids="111 222",
                          seed_handoff=True)
    assert not (ch / "memory" / "handoff.md").exists()


def test_continue_restart_clears_a_stale_note(tmp_path):
    """TC3 — --continue keeps the whole conversation; a leftover note is stale by definition."""
    _, _, ch = run_script(tmp_path, "--continue", systemctl_rc=0, pgrep_pids="111 222",
                          seed_handoff=True)
    assert not (ch / "memory" / "handoff.md").exists()
