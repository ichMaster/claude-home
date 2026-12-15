"""Literal KEY=value loader for the .env files — the Python mirror of voice/envload.sh.

Parsed, never executed: a $(…) or a backtick in a value is data, not a command (t1303), and
a malformed line costs that line, not the channel. An optional `export ` prefix and one pair
of matching surrounding quotes are tolerated — the shapes sourcing used to accept
(t1339/t1345/t1348). One canonical copy per language, so the parsers cannot diverge again
(t1355/t1356: digest.py kept a raw split that broke on quotes, inbox.py one that dropped
export lines).
"""
import re
from pathlib import Path

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def load(file) -> dict:
    f = Path(file).expanduser()
    if not f.exists():
        return {}
    out = {}
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not _KEY.fullmatch(key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key] = value
    return out
