"""t1365 — start.sh must name the Claude binary it launches instead of inferring it from
PATH: the user-local build under ~/.local/bin (updatable without root) wins over anything
earlier on PATH, NOOS_CLAUDE_BIN overrides both, and a machine with only the packaged build
still starts."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _world(tmp_path):
    """A home with the files start.sh needs, plus a stub that stops the restart loop."""
    home = tmp_path
    ch = home / "claude-home"
    proj = home / ".claude" / "projects" / "-home-ich-claude-home"
    vbin = ch / ".venv-voice" / "bin"
    for d in (ch, proj, vbin):
        d.mkdir(parents=True)
    (ch / "persona.md").write_text("persona")
    (vbin / "python").write_text("#!/bin/sh\nexit 0\n")
    (vbin / "python").chmod(0o755)
    return home, proj


def _stub(path: Path, tag: str, log: Path):
    """A fake claude that records which copy of itself ran, then kills the loop."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n"
                    f'echo "{tag}" >> "{log}"\n'
                    "kill $PPID\n"
                    "exit 0\n")
    path.chmod(0o755)


def _run(home: Path, env_extra=None):
    # start.sh exports its own PATH, so the inherited one cannot be used to plant a stub:
    # $HOME/.bun/bin is the one directory it puts AHEAD of ~/.local/bin, which makes it the
    # honest place to put a decoy.
    env = {"HOME": str(home), "NOOS_RESTART_DELAY": "0",
           "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    env.update(env_extra or {})
    subprocess.run(["bash", str(ROOT / "start.sh")], check=False, timeout=30,
                   capture_output=True, env=env)


def test_local_build_wins_over_path(tmp_path):
    """TC1 — ~/.local/bin/claude runs even when another claude sits earlier on PATH."""
    home, _ = _world(tmp_path)
    log = home / "which.log"
    _stub(home / ".local" / "bin" / "claude", "local", log)
    _stub(home / ".bun" / "bin" / "claude", "decoy", log)

    _run(home)

    assert log.read_text().split() == ["local"]


def test_falls_back_to_path_without_a_local_build(tmp_path):
    """TC2 — with no ~/.local/bin/claude, the PATH copy (the packaged build) still starts."""
    home, _ = _world(tmp_path)
    log = home / "which.log"
    _stub(home / ".bun" / "bin" / "claude", "packaged", log)
    assert not (home / ".local" / "bin" / "claude").exists()

    _run(home)

    assert log.read_text().split() == ["packaged"]


def test_env_override_beats_both(tmp_path):
    """TC3 — NOOS_CLAUDE_BIN names the binary outright."""
    home, _ = _world(tmp_path)
    log = home / "which.log"
    _stub(home / ".local" / "bin" / "claude", "local", log)
    chosen = home / "pinned" / "claude"
    _stub(chosen, "pinned", log)

    _run(home, env_extra={"NOOS_CLAUDE_BIN": str(chosen)})

    assert log.read_text().split() == ["pinned"]
