#!/usr/bin/env python3
"""PostToolUse hook: records only the calls that change something.

Reads the hook JSON from stdin: {session_id, cwd, tool_name, tool_input, tool_response}
and appends a line to changelog/YYYY-MM-DD.jsonl. Reads (cat, grep, ls, sed -n…) are
not logged — this is a log of changes, not of lookups. The hook must stay silent: any
error is swallowed and the exit code is 0.
"""
import json, os, re, sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from noosconf import conf, path

LOG_DIR = str(path("changelog.dir"))
MAX_DETAIL = conf("changelog.max_detail_chars", 400)

# commands that leave a trace in the system
MUTATING = re.compile(
    r"(^|[;&|\n]\s*)(rm|rmdir|mv|cp|mkdir|touch|ln|chmod|chown|truncate|dd|tee|install|patch"
    r"|systemctl|loginctl|crontab|timedatectl|apt|apt-get|dpkg|snap|pip|pip3|npm|pnpm|yarn|cargo|go"
    r"|git|sqlite3|psql|mysql|docker|podman|tmux|kill|pkill|killall|virtualenv|curl|wget)\b"
    r"|\bsed\s+(-[a-zA-Z]*i|--in-place)"
    r"|>>?\s*(?!/dev/null\b)[^&\s]"              # a redirect to the bit bucket is no write (t1333)
    r"|\bpython\S*\s+(?:-m\s+)?\S*ingest\b"      # ingest always mutates the index, also
                                                 # when run as `python -m memory.ingest` (t1336)
    r"|\bpython\S*\s.*\s(write|add|rm|pin)\b"    # a mutating subcommand as its own word, not
                                                 # a substring of a path or flag (t1333, t1336)
    r"|\bstore\.py\s+(done|defer|start|stop|cancel|link|unlink|edit|block)\b"
                                                 # every store.py mutator, not only add — the
                                                 # /done flow was invisible to /changes (t1342)
)
# clearly harmless, even if it matched above
READONLY = re.compile(
    r"^\s*(cat|less|head|tail|ls|stat|wc|grep|rg|find|file|df|du|ps|free|uptime|date|which|whoami|env|pwd)\b"
    r"|^\s*git\s+(status|log|diff|show|branch|remote|rev-parse)\b"
    r"|^\s*systemctl\s+(--user\s+)?(status|list-timers|list-units|show|cat|is-active|is-enabled)\b"
    r"|^\s*(pip|pip3|npm)\s+(list|show|freeze)\b"
    r"|^\s*sed\s+-n\b"
)


def classify(payload):
    """-> (kind, target, detail), or None when the call is not worth logging."""
    tool = payload.get("tool_name") or ""
    inp = payload.get("tool_input") or {}
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = inp.get("file_path") or inp.get("notebook_path") or "?"
        if tool == "Write":
            detail = f"{len((inp.get('content') or '').splitlines())} рядків"
        else:
            detail = (inp.get("old_string") or "")[:80].replace("\n", " ⏎ ")
        return tool.lower(), path, detail
    if tool == "Bash":
        cmd = (inp.get("command") or "").strip()
        if not cmd:
            return None
        matches = list(MUTATING.finditer(cmd))
        if not matches:
            return None
        # A readonly head may only veto what it actually covers: `cat > f <<EOF`,
        # `tail x > y` and `cat a && rm b` start with a read but go on to write, and
        # suppressing on the first verb alone lost those writes entirely (t1173).
        ro = READONLY.search(cmd)
        if ro and all(mm.start() < ro.end() for mm in matches):
            return None
        # label the event with the verb that made the command count as mutating —
        # the first match beyond the readonly head, not the first token
        m = next((mm for mm in matches if not ro or mm.start() >= ro.end()), matches[0])
        verb = next((g for g in m.groups()[1:] if g), None) or m.group(0).strip()
        verb = verb.strip(" ;&|")
        if verb.startswith(">"):
            redir = re.search(r">>?\s*([^&\s]\S*)", cmd)
            verb = "запис → " + redir.group(1) if redir else "запис у файл"
        detail = " ⏎ ".join(x.strip() for x in cmd.splitlines() if x.strip())
        return "bash", verb, detail[:MAX_DETAIL]
    return None


def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return
    try:
        res = classify(payload)
        if not res:
            return
        kind, target, detail = res
        home = os.path.expanduser("~")
        if target.startswith(home):
            target = "~" + target[len(home):]
        rec = {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "kind": kind,
            "target": target,
            "detail": detail,
            "session": (payload.get("session_id") or "")[:8],
            "cwd": payload.get("cwd") or "",
        }
        os.makedirs(LOG_DIR, exist_ok=True)
        day = datetime.now().strftime("%Y-%m-%d")
        with open(os.path.join(LOG_DIR, f"{day}.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


if __name__ == "__main__":
    main()
