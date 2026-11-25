"""t1261 — run.sh used its raw argument as a file path, so an allowlisted headless call
could traverse out of status/cache and overwrite any .json file (including the Claude
credentials). The id must be validated before any path is built from it."""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "status" / "run.sh"

PROBE_OK = (
    "#!/usr/bin/env python3\n"
    "import json\n"
    "print(json.dumps({'id': 'ok', 'ok': True, 'severity': 'info',"
    " 'text': 'все добре', 'ttl': 60}, ensure_ascii=False))\n"
)
PROBE_NEWS = (
    "#!/usr/bin/env python3\n"
    "import json, sys\n"
    "print(json.dumps({'id': 'news', 'ok': True, 'severity': 'info',"
    " 'text': 'тема ' + sys.argv[1], 'ttl': 60}, ensure_ascii=False))\n"
)


def _fake_home(tmp_path: Path) -> Path:
    """A claude-home the script's `cd $HOME/claude-home` lands in, with a stub venv."""
    home = tmp_path
    repo = home / "claude-home"
    (repo / "status" / "probes").mkdir(parents=True)
    (repo / "status" / "cache").mkdir(parents=True)
    bindir = repo / ".venv-voice" / "bin"
    bindir.mkdir(parents=True)
    (bindir / "python").symlink_to(sys.executable)
    (repo / "status" / "probes" / "ok.py").write_text(PROBE_OK, encoding="utf-8")
    (repo / "status" / "probes" / "news.py").write_text(PROBE_NEWS, encoding="utf-8")
    for p in (repo / "status" / "probes").iterdir():
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return home


def _run(home: Path, *ids: str):
    env = dict(os.environ, HOME=str(home))
    return subprocess.run(["bash", str(SCRIPT), *ids],
                          capture_output=True, text=True, env=env, timeout=30)


def test_traversal_id_cannot_write_outside_cache(tmp_path):
    """TC1 (regression): '../../.claude/settings' must not touch .claude/settings.json."""
    home = _fake_home(tmp_path)
    target = home / "claude-home" / ".claude" / "settings.json"
    target.parent.mkdir(parents=True)
    target.write_text('{"hooks": "precious"}', encoding="utf-8")

    out = _run(home, "../../.claude/settings")

    assert target.read_text(encoding="utf-8") == '{"hooks": "precious"}'
    data = json.loads(out.stdout)
    assert len(data) == 1
    assert data[0]["severity"] == "warn"
    # nothing new appeared outside the cache directory
    cache = home / "claude-home" / "status" / "cache"
    assert list(cache.iterdir()) == []


def test_normal_probe_still_runs(tmp_path):
    """TC2: a plain id works and is cached."""
    home = _fake_home(tmp_path)
    out = _run(home, "ok")
    data = json.loads(out.stdout)
    assert data[0]["id"] == "ok" and data[0]["ok"] is True
    assert (home / "claude-home" / "status" / "cache" / "ok.json").is_file()


def test_cyrillic_news_topic_is_accepted(tmp_path):
    """TC3: news:тема is the one non-ASCII id class and must pass the guard."""
    home = _fake_home(tmp_path)
    out = _run(home, "news:енергетика")
    data = json.loads(out.stdout)
    assert data[0]["text"] == "тема енергетика"


def test_quote_in_id_does_not_blank_the_run(tmp_path):
    """TC4: a double quote in the id is refused without corrupting the aggregate."""
    home = _fake_home(tmp_path)
    out = _run(home, 'bad"probe', "ok")
    data = json.loads(out.stdout)
    assert len(data) == 2
    assert data[0]["severity"] == "warn"
    assert data[1]["id"] == "ok"
