"""What was built and how it was reviewed — the collectors for screen 10.

The process (CLAUDE.md § Development process) is real and invisible: a task, a spec, tests
written first, a commit naming the task id, a security reading of the staged diff, a
nightly self-review. The verdicts are spoken once into a chat and scroll away. This module
reconstructs the record from what is on disk — git, `tasks/`, `tests/`, and the two report
directories — and is read-only, like all of phase 2.

Parsing note: the review reports are Markdown this project generates itself, so reading
their headings is reading a format we control. Anything that does not match is handed back
raw rather than guessed at.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from noosconf import conf                                               # noqa: E402

HOME = Path(__file__).resolve().parents[1]
SPECS = HOME / "tasks" / "specs"
TESTS = HOME / "tests"
COMMIT_REVIEW = HOME / "status" / "state" / "commit-review"

TASK_ID = re.compile(r"\((t\d{3,5})\)")
# `## High` / `## Medium (…)` / `## Low (reported, not fixed)` and the findings under them
SEVERITY_HEAD = re.compile(r"^##\s+(High|Medium|Low)\b", re.IGNORECASE | re.MULTILINE)
ANY_HEAD = re.compile(r"^##\s", re.MULTILINE)
FINDING_HEAD = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
# The nightly review writes its findings as numbered or bulleted list items with the title
# in bold, not as `###` headings — so the panel counted a night that found thirteen as zero,
# and said «parsed» about it (t1110). Both shapes are ours; both are read.
# DOTALL because a finding's bold title regularly wraps across two lines in these reports.
FINDING_ITEM = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+\*\*(.+?)\*\*",
                          re.MULTILINE | re.DOTALL)
VERDICT = re.compile(r"(\d+)\s*(High|Medium|Low)", re.IGNORECASE)
LOG_FORMAT = "%H%x1f%cI%x1f%s%x1f%an"


def git(*args: str) -> str:
    out = subprocess.run(["git", *args], capture_output=True, text=True,
                         cwd=str(HOME), timeout=30)
    return out.stdout if out.returncode == 0 else ""


def ahead_hashes() -> set[str] | None:
    """Commits not yet on the public remote, or `None` when there is no answer — a missing
    remote ref or a failed git must not be rendered as "everything is pushed"."""
    try:
        out = subprocess.run(["git", "rev-list", "origin/main..HEAD"], capture_output=True,
                             text=True, cwd=str(HOME), timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return {h.strip() for h in out.stdout.splitlines() if h.strip()}


def commit_rows(log: str, ahead: set[str] | None = None) -> list[dict]:
    """Parse `git log --format=LOG_FORMAT` into rows.

    A commit with no `(t####)` is flagged rather than quietly accepted: the process says
    there should not be one, and the screen is where that shows.
    """
    ahead = ahead or set()
    rows = []
    for line in (log or "").splitlines():
        parts = line.split("\x1f")
        if len(parts) < 3:
            continue
        sha, when, subject = parts[0], parts[1], parts[2]
        m = TASK_ID.search(subject)
        rows.append({
            "sha": sha,
            "short": sha[:7],
            "date": when[:16].replace("T", " "),
            "subject": subject,
            "task": m.group(1) if m else "",
            "no_task": not m,
            "local": sha in ahead,
            "author": parts[3] if len(parts) > 3 else "",
        })
    return rows


def commit_detail(row: dict, tasks: dict | None = None) -> dict:
    """The spec, the tests and the security reading behind one commit.

    Every absence is named. A spec that does not exist is `None` and rendered as missing —
    the one thing this screen must never do is make an unchecked commit look checked.
    """
    task_id = row.get("task") or ""
    spec = SPECS / f"{task_id}.md" if task_id else None
    tests = []
    if task_id and TESTS.is_dir():
        for f in sorted(TESTS.glob("test_*.py")):
            try:
                if task_id in f.read_text(encoding="utf-8", errors="replace"):
                    tests.append(f.name)
            except OSError:
                continue
    # The committing session writes the reading while the panel may be reading it; a read
    # landing mid-character must cost a replacement char, not a 500 on the whole screen.
    review_text = None
    # Both spellings of the sha are ours: the readings written by hand use the short form git
    # prints, the scripted ones the long one. Looking up only the 40-character name made the
    # screen say «не записано» about 25 of the 39 readings on disk — the one claim on this
    # page a reader acts on, since the morning push depends on it (t1110).
    sha = str(row.get("sha") or "")
    for candidate in ([COMMIT_REVIEW / f"{sha}.md", COMMIT_REVIEW / f"{sha[:7]}.md"]
                      if sha else []):
        if candidate.is_file():
            try:
                review_text = candidate.read_text(encoding="utf-8", errors="replace")
            except OSError:
                review_text = None                # unreadable = not recorded, never invented
            break
    title = ""
    if tasks and task_id in tasks:
        title = tasks[task_id].get("title", "")
    return {
        "task_title": title,
        "spec": str(spec.relative_to(HOME)) if spec and spec.is_file() else None,
        "tests": tests,
        "review": review_text,
    }


# What the change-log table renders; the record also carries `cwd` and `session`, where
# "/home/ich" and hex ids would make every common needle match every single row.
SEARCH_FIELDS = ("ts", "kind", "target", "detail")


def filter_changes(rows: list[dict], query: str) -> list[dict]:
    """Case-insensitive match over the fields the table actually shows."""
    needle = (query or "").strip().lower()
    if not needle:
        return rows
    return [r for r in rows
            if any(needle in str(r.get(f) or "").lower() for f in SEARCH_FIELDS)]


def files_of(sha: str) -> list[str]:
    return [f for f in git("show", "--name-only", "--format=", sha).splitlines() if f.strip()]


# --- the nightly reviews ----------------------------------------------------------------

def findings(report: str) -> dict[str, list[str]]:
    """Finding titles grouped by severity, from a scan report's own headings.

    Returns `{}` for anything that does not look like one of our reports, so the caller can
    show it raw instead of pretending to have understood it.
    """
    out: dict[str, list[str]] = {}
    marks = list(SEVERITY_HEAD.finditer(report or ""))
    if not marks:
        return {}
    for m in marks:
        # The section ends at the next `## ` heading of ANY kind: the scans end with a
        # `## Checked and cleared` section whose entries are not findings of anything.
        nxt = ANY_HEAD.search(report, m.end())
        end = nxt.start() if nxt else len(report)
        severity = m.group(1).lower()
        section = report[m.end():end]
        titles = [t.group(1).strip() for t in FINDING_HEAD.finditer(section)]
        titles += [t.group(1).strip() for t in FINDING_ITEM.finditer(section)]
        out.setdefault(severity, []).extend(titles)
    return out


def verdict_counts(report: str) -> dict[str, int]:
    """Counts from a report's own verdict line — the fallback for a report whose findings
    this parser does not recognise, and the only honest way to show a genuinely clean night
    without inventing zeros (t1110)."""
    head = (report or "")[:1500]
    line = next((ln for ln in head.splitlines()
                 if "ердикт" in ln or "erdict" in ln.lower()), "")
    got = {m.group(2).lower(): int(m.group(1)) for m in VERDICT.finditer(line)}
    return got if {"high", "medium", "low"} <= set(got) else {}


def review_nights(report_dir: Path | None = None) -> list[dict]:
    """One row per review: its date, the scan and fix reports, and counts by severity."""
    d = report_dir or (HOME / str(conf("codereview.report_dir", "status/state/code-review")))
    if not d.is_dir():
        return []
    nights: dict[str, dict] = {}
    for f in sorted(d.glob("*.md")):
        name = f.stem
        kind = "fixes" if name.endswith("-fixes") else "scan" if name.endswith("-scan") else ""
        if not kind:
            continue
        key = name.rsplit("-", 1)[0]
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        night = nights.setdefault(key, {"key": key, "date": key[:10], "scan": "",
                                        "fixes": "", "counts": {}, "parsed": False})
        night[kind] = text
        if kind == "scan":
            found = findings(text)
            counts = {k: len(v) for k, v in found.items()}
            # The report's own verdict line wins where it exists: it is the author's count,
            # and this parser can miss an item whose shape it does not know. `{severity: []}`
            # used to be truthy and rendered as real zeros — the one shape that slipped past
            # both guards (t1110).
            stated = verdict_counts(text)
            night["counts"] = stated or counts
            night["listed"] = counts
            night["parsed"] = bool(stated) or any(counts.values())
    return sorted(nights.values(), key=lambda n: n["key"], reverse=True)


def fixed_text(fixes: str) -> str:
    """The part of a fixes report that actually means "fixed": every report also NAMES the
    Lows it deliberately left open, and naming is not fixing (t1206) — five real titles were
    silently missing from the backlog. Sections under a left-open heading are cut before
    matching; exclusion rather than a "Fixed"-heading allowlist, because one real report
    titles its fixed sections «High»/«Medium». No headings → the whole text, as before."""
    out, drop = [], False
    for line in fixes.splitlines():
        if line.startswith("## "):
            h = line.lower()
            # "not fixed" / "unfixed": the 2026-12-03 report's heading variant kept three
            # genuinely open Lows out of the backlog (t1338)
            drop = any(w in h for w in ("left open", "не виправ", "відкрит",
                                        "not fixed", "unfixed"))
        if not drop:
            out.append(line)
    return "\n".join(out)


def open_lows(nights: list[dict]) -> list[dict]:
    """Low findings across every night, deduplicated, oldest first.

    Lows are reported and never fixed, so they accumulate where nobody sees the pile grow.
    Keeping the night each was first raised is the whole point: an item that has been open
    for a fortnight says something an item raised last night does not.
    """
    seen: dict[str, dict] = {}
    fixed = "\n".join(fixed_text(n.get("fixes", "")) for n in nights).lower()
    for night in sorted(nights, key=lambda n: n["key"]):
        for title in findings(night.get("scan", "")).get("low", []):
            key = title.split("(")[0].strip().lower()
            # A Low that a fix report names is no longer open. Listing it as the backlog of
            # known-but-ignored was the opposite of what the screen promises (t1110).
            if key and key[:60] in fixed:
                continue
            seen.setdefault(key, {"title": title, "since": night["date"],
                                  "nights": 0})["nights"] += 1
    return list(seen.values())
