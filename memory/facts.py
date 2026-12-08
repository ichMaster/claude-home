#!/usr/bin/env python
"""Facts worth remembering between sessions.

  memory/facts.py add "text" [--pin 1|2|0] [--tag name ...]
  memory/facts.py list [--all]
  memory/facts.py prompt          # the block injected into the system prompt
  memory/facts.py rm <id>
  memory/facts.py pin <id> <0|1|2>

Every fact is a separate file in the facts directory. Importance levels:
  1 — critical, always in the prompt
  2 — important, included if room is left
  0 — search only

Limits and the directory come from config.json (section `memory`).
"""
import sys, re, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from noosconf import atomic_write_text, conf, keep_version, path

DIR = path("memory.facts_dir")
MAX_FACTS = conf("memory.max_facts", 100)
MAX_IN_PROMPT = conf("memory.max_facts_in_prompt", 25)
MAX_LEN = conf("memory.max_fact_chars", 240)


def slug(text):
    s = re.sub(r"[^\w\s-]", "", text.lower())[:40]
    return re.sub(r"\s+", "-", s.strip()) or "fact"


def _pin(value, fname):
    """A malformed pin reads as 0: one bad file must not empty the store (t1264)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        print(f"факт {fname}: нечислове pin «{value}» — читаю як 0", file=sys.stderr)
        return 0


def load():
    out = []
    for f in sorted(DIR.glob("*.md")):
        try:
            raw = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            # one unreadable file must not empty the store — the same net _pin() is for a
            # malformed value (t1264): start.sh discards stderr, so a raise here booted
            # the next session with zero pinned facts and no notice (t1313)
            print(f"факт {f.name}: не читається ({e.__class__.__name__}) — пропускаю",
                  file=sys.stderr)
            continue
        meta, _, body = raw.partition("\n---\n")
        head = {}
        for line in meta.strip().strip("-").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                head[k.strip()] = v.strip()
        out.append({"file": f, "id": f.stem, "pin": _pin(head.get("pin", 0), f.name),
                    "tags": head.get("tags", ""), "added": head.get("added", ""),
                    "text": body.strip()})
    return out


def add(text, pin, tags):
    DIR.mkdir(parents=True, exist_ok=True)
    facts = load()
    if len(facts) >= MAX_FACTS:
        print(f"у сховищі вже {len(facts)} фактів (ліміт {MAX_FACTS}) — "
              f"прибери застаріле через rm", file=sys.stderr)
    base = slug(text); name = base; i = 2
    while (DIR / f"{name}.md").exists():
        name = f"{base}-{i}"; i += 1
    today = datetime.date.today().isoformat()
    atomic_write_text(
        DIR / f"{name}.md",
        f"---\npin: {pin}\ntags: {','.join(tags)}\nadded: {today}\n---\n{text.strip()}\n")
    print(name)


def fact_file(fid, base=None):
    """The file for one fact id — strictly inside the facts directory, or None.

    The id reaches `rm` and `pin` from the panel's form (t1082), and the panel has no
    authentication: without this check `rm "../../persona"` deleted any `.md` the user
    can write, anywhere on the disk.
    """
    base = Path(base or DIR).resolve()
    p = (base / f"{fid}.md").resolve()
    return p if p.parent == base else None


def set_pin(p, level):
    """Rewrite one fact's pin level through the versioned atomic write: a fact file is
    precious (t1080), so the copy comes for free — the raw rewrite this replaces kept
    nothing and a crash mid-write could tear the file (t1083). The level is judged here,
    not at the callers: a non-numeric value written into the file makes load() raise for
    every command after, which silently empties the prompt's facts block (t1087)."""
    level = int(level)
    if level not in (0, 1, 2):
        raise ValueError(f"pin має бути 0, 1 або 2, не {level}")
    s = p.read_text(encoding="utf-8")
    # repair, don't skip: the malformed headers load() tolerates (pin: abc, pin:2, a
    # missing line — t1264) made the old `^pin: \d+` sub a silent no-op that still
    # reported «→ pin N» (t1325). Only the header is touched, never the body.
    meta, sep, body = s.partition("\n---\n")
    if not sep:
        raise ValueError(f"{p.name}: без заголовка «---» — pin нема куди писати")
    meta, n = re.subn(r"^pin:[^\n]*$", f"pin: {level}", meta, count=1, flags=re.M)
    if n == 0:
        meta += f"\npin: {level}"
    atomic_write_text(p, meta + sep + body)


def prompt():
    """The pinned block: most important first, trimmed to the prompt budget."""
    facts = sorted([f for f in load() if f["pin"] > 0],
                   key=lambda f: (f["pin"], f["added"]))[:MAX_IN_PROMPT]
    if not facts:
        return ""
    lines = ["## Факти, які треба пам'ятати", ""]
    for f in facts:
        t = " ".join(f["text"].split())
        if len(t) > MAX_LEN:
            t = t[:MAX_LEN - 1].rstrip() + "…"
        lines.append(f"- {t}")
    lines += ["", "(решта фактів і весь архів розмов — через ./memory/search.sh)"]
    return "\n".join(lines)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "add":
        args = sys.argv[2:]
        pin, tags, text = 1, [], []
        i = 0
        while i < len(args):
            if args[i] == "--pin": pin = int(args[i + 1]); i += 2
            elif args[i] == "--tag": tags.append(args[i + 1]); i += 2
            else: text.append(args[i]); i += 1
        if pin not in (0, 1, 2):              # the creation path of a bad header (t1325)
            print("pin має бути 0, 1 або 2", file=sys.stderr); sys.exit(1)
        add(" ".join(text), pin, tags)
    elif cmd == "prompt":
        print(prompt())
    elif cmd == "rm":
        p = fact_file(sys.argv[2])
        if p is None or not p.is_file():
            print(f"немає такого факту: {sys.argv[2]}", file=sys.stderr); sys.exit(1)
        # a deleted fact is the one case where there is no later write to keep a copy for,
        # so the copy is taken here — a wrong `rm` is recoverable with tools/versions.py
        keep_version(p)
        p.unlink(); print(f"видалено {sys.argv[2]}")
    elif cmd == "pin":
        try:
            int(sys.argv[3])
        except (IndexError, ValueError):
            print("pin має бути 0, 1 або 2", file=sys.stderr); sys.exit(1)
        p = fact_file(sys.argv[2])
        if p is None or not p.is_file():
            print(f"немає такого факту: {sys.argv[2]}", file=sys.stderr); sys.exit(1)
        try:
            set_pin(p, sys.argv[3])
        except ValueError as e:               # range or an unrepairable file (t1325)
            print(e, file=sys.stderr); sys.exit(1)
        print(f"{sys.argv[2]} → pin {sys.argv[3]}")
    else:
        facts = load()
        show_all = "--all" in sys.argv
        for f in sorted(facts, key=lambda f: (f["pin"] == 0, f["pin"], f["id"])):
            if f["pin"] == 0 and not show_all:
                continue
            t = " ".join(f["text"].split())
            print(f"[pin {f['pin']}] {f['id']:34} {t[:90]}")
        print(f"\nвсього {len(facts)} з {MAX_FACTS}; у підказку йде до {MAX_IN_PROMPT}")


# the guard matters: the panel loads this file as a module to borrow load(), and an
# unguarded dispatch printed the whole fact store into the journal per page view (t1081)
if __name__ == "__main__":
    main()
