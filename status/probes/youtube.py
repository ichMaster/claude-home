#!/usr/bin/env python
"""Probe: new videos from the channels we follow.

Source is YouTube's per-channel RSS — plain HTTPS, no API key and no OAuth, so it
works headless too:
    https://www.youtube.com/feeds/videos.xml?channel_id=UC...

Channels come from config.json (`probes.youtube.channels`), each entry being
{"name": "...", "id": "UC..."} or {"name": "...", "handle": "@name"}. A handle is
resolved to a channel id once and cached in state, because the RSS endpoint only
accepts ids.

State (`status/state/youtube.json`) keeps the ids already reported, so "new" means
"not seen at the previous check" rather than "published recently".

With hundreds of subscriptions, polling every feed on every run would be both slow and
rude to YouTube, so each run takes a rotating window of `probes.youtube.per_run`
channels (the cursor lives in state) and fetches them in a small thread pool. Channels
listed in `probes.youtube.priority` are polled on every run regardless of the window.
"""
import html, json, re, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from noosconf import atomic_write_text, conf, locked, path

STATE = path("paths.home") / "status" / "state" / "youtube.json"
FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
TTL = conf("probes.youtube.ttl", 1800)
MAX_AGE_DAYS = conf("probes.youtube.max_age_days", 3)
# every run appends what it found to state["pending"]; `--drain` prints the whole
# accumulated set and clears it, which is how the once-a-day YouTube digest works
# despite each run only polling a rotating window of channels
DRAIN = "--drain" in sys.argv
LAST = "--last" in sys.argv        # reprint the previous digest instead of draining
MAX_SHOWN = conf("probes.youtube.max_shown", 6)
PER_RUN = conf("probes.youtube.per_run", 80)
WORKERS = conf("probes.youtube.workers", 8)
PRIORITY = set(conf("probes.youtube.priority", []))
SKIP_SHORTS = conf("probes.youtube.skip_shorts", True)
DELAY = conf("probes.youtube.request_delay_sec", 0.4)
SEEN_CAP = conf("probes.youtube.seen_cap", 4000)
COOLDOWN_MIN = conf("probes.youtube.block_cooldown_min", 120)
UA = {"User-Agent": "Mozilla/5.0"}


def out(**kw):
    kw.setdefault("id", "youtube")
    kw.setdefault("ttl", TTL)
    print(json.dumps(kw, ensure_ascii=False))
    sys.exit(0)


def fetch(url, timeout=20):
    # YouTube soft-blocks the feeds endpoint when it is hit too fast: every channel
    # starts answering 404 while the channel pages still return 200
    if DELAY:
        time.sleep(DELAY)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def resolve_handle(handle):
    """A handle page carries the channel id in a meta tag; resolved once, then cached."""
    page = fetch(f"https://www.youtube.com/{handle.lstrip('@').join(['@', ''])}")
    m = re.search(r'"channelId":"(UC[\w-]{20,})"', page)
    return m.group(1) if m else None


def entries(xml):
    """Minimal Atom parsing: id, title, link, published — no external dependencies."""
    out_ = []
    for block in re.findall(r"<entry>(.*?)</entry>", xml, re.S):
        def tag(name, attr=None):
            if attr:
                m = re.search(rf'<{name}[^>]*{attr}="([^"]+)"', block)
            else:
                m = re.search(rf"<{name}>(.*?)</{name}>", block, re.S)
            # Atom text is XML-escaped: a title with «&» arrives as «&amp;» and, stored
            # raw, reaches the digest, the synthesizer and the search archive (t1276).
            return html.unescape(m.group(1).strip()) if m else ""
        out_.append({"vid": tag("yt:videoId"), "title": tag("title"),
                     "link": tag("link", "href"), "published": tag("published"),
                     "author": tag("name")})
    return out_


def load_state(state_file):
    """A kill mid-write leaves torn JSON; starting fresh beats a probe that crashes on
    every subsequent run until the file is deleted by hand (t1044)."""
    try:
        return json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def trim_seen(order, cap=4000):
    """Trim the seen list by recency. Sorting ids and keeping the tail evicted recently-seen
    ids whose random id sorted low, so their videos were re-reported (t1044). `order` is
    insertion-ordered; a re-seen id counts from its newest position."""
    out_, have = [], set()
    for vid in reversed(order):
        if vid not in have:
            have.add(vid)
            out_.append(vid)
            if len(out_) >= cap:
                break
    return out_[::-1]


def update_archive(archive, fresh):
    """Merge fresh entries into the topic-search archive: trim by age, dedupe by link,
    replace atomically under a lock. A bare write_text truncated the file first, so a power
    cut mid-write lost the 45-day history the feeds (~15 entries a channel) cannot give
    back, and two overlapping writers dropped each other's records — the same torn-write
    failure t1044 fixed on youtube.json (t1191)."""
    with locked(archive):
        kept = []
        if archive.exists():
            keep_after = (datetime.now(timezone.utc)
                          - timedelta(days=conf("probes.youtube.archive_days", 45))).isoformat()
            for line in archive.read_text(encoding="utf-8").splitlines():
                if line.strip() and line.find('"published": "') > 0:
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if rec.get("published", "") >= keep_after:
                        kept.append(rec)
        have = {r.get("link") for r in kept}
        kept += [{"channel": e["channel"], "title": e["title"], "link": e["link"],
                  "published": e["published"]} for e in fresh if e["link"] not in have]
        atomic_write_text(archive, "".join(json.dumps(r, ensure_ascii=False) + "\n"
                                           for r in kept[-20000:]))


def active_channels(channels: list) -> list:
    """The polling list without the channels switched off on the panel's Sources screen:
    it writes {"off": true} per entry, and until now nothing read it — the UI confirmed a
    change with no effect anywhere (t1221)."""
    return [c for c in channels if not c.get("off")]


def main():
    channels = conf("probes.youtube.channels", [])
    if not channels:
        out(ok=False, severity="warn", ttl=3600,
            text="YouTube: канали не налаштовані. Додай їх у config.json → "
                 "probes.youtube.channels (назва + id або handle)")
    # after the not-configured check, so «не налаштовані» keeps meaning exactly that
    channels = active_channels(channels)

    if LAST:
        saved = STATE.parent / "youtube-last-digest.json"
        if not saved.exists():
            out(ok=False, severity="warn", text="Попереднього дайджесту не збережено")
        data = json.loads(saved.read_text(encoding="utf-8"))
        items = data.get("items", [])
        lines = [f"YouTube, дайджест від {data['drained_at'][:16].replace('T', ' ')}: {len(items)} відео"]
        for e in items:
            lines.append(f"  • {e['channel']}: {e['title']}\n    {e['link']}")
        out(ok=True, severity="info", value={"new": len(items), "items": items},
            text="\n".join(lines))

    # one writer at a time: everything from here to the final save is one read-modify-write
    # of STATE, and an overlapping --drain and poll kept only the later read's view —
    # resurrecting drained videos into the next digest or wiping the poll's seen/pending
    # (t1304). Held to process exit on purpose: out() leaves through sys.exit, and the
    # flock dies with the process, so it can never stay stuck.
    lock = locked(STATE)
    lock.__enter__()
    state = load_state(STATE)
    pending = state.get("pending", [])

    # circuit breaker: while YouTube is blocking us, stop hammering it
    blocked_until = state.get("blocked_until", "")
    blocked = bool(blocked_until) and datetime.now(timezone.utc).isoformat() < blocked_until
    if blocked and not DRAIN:
        out(ok=True, severity="quiet", ttl=600,
            value={"new": 0, "blocked_until": blocked_until},
            text=f"YouTube: опитування призупинено до {blocked_until[11:16]} UTC — "
                 f"сервіс віддавав 404 на всі канали")
    seen_order = list(state.get("seen", []))
    seen = set(seen_order)


    def mark_seen(vid):
        if vid not in seen:
            seen.add(vid)
            seen_order.append(vid)


    resolved = state.get("resolved", {})
    cutoff = datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)

    fresh, broken = [], []

    # rotate through the subscription list so one run touches a bounded slice of it
    cursor = int(state.get("cursor", 0))
    if blocked:
        # a drain during an active block polls nothing: the digest is pending, which is
        # local data — re-polling here re-triggered the breaker and exited before the
        # drain, so the evening digest vanished (t1326)
        ordered = []
    else:
        ordered = [c for c in channels if (c.get("name") or c.get("id")) in PRIORITY]
        rest = [c for c in channels if c not in ordered]
        if rest:
            window = rest[cursor:cursor + PER_RUN]
            if len(window) < PER_RUN:
                window += rest[: PER_RUN - len(window)]
            cursor = (cursor + PER_RUN) % len(rest)
            ordered += window


    def poll(ch):
        name = ch.get("name") or ch.get("handle") or ch.get("id")
        cid = ch.get("id") or resolved.get(ch.get("handle", ""))
        try:
            if not cid and ch.get("handle"):
                cid = resolve_handle(ch["handle"])
                if cid:
                    resolved[ch["handle"]] = cid
            if not cid:
                return name, [], "не знайшов id каналу"
            found = []
            for e in entries(fetch(FEED.format(cid))):
                if not e["vid"] or e["vid"] in seen:
                    continue
                try:
                    when = datetime.fromisoformat(e["published"])
                except ValueError:
                    when = datetime.now(timezone.utc)
                # Shorts are the bulk of the feed and almost never worth an interruption
                if SKIP_SHORTS and "/shorts/" in e["link"]:
                    mark_seen(e["vid"])
                    continue
                e["channel"], e["when"] = name, when
                found.append(e)
            return name, found, None
        except Exception as exc:
            return name, [], str(exc)


    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for name, found, err in pool.map(poll, ordered):
            if err:
                broken.append(f"{name}: {err}")
                continue
            for e in found:
                if e["when"] < cutoff:
                    mark_seen(e["vid"])     # old video seen for the first time: remember, do not report
                else:
                    fresh.append(e)

    # all requests failing means a block, not 600 dead channels
    if ordered and len(broken) >= max(3, int(0.8 * len(ordered))):
        until = (datetime.now(timezone.utc) + timedelta(minutes=COOLDOWN_MIN)).isoformat()
        state["blocked_until"] = until
        atomic_write_text(STATE, json.dumps({**state, "pending": pending},
                                            ensure_ascii=False, indent=1))
        out(ok=False, severity="warn", ttl=600,
            value={"new": 0, "blocked_until": until, "errors": broken[:3]},
            text=f"YouTube: {len(broken)} з {len(ordered)} каналів віддали помилку — схоже на "
                 f"тимчасове блокування. Пауза на {COOLDOWN_MIN} хв.")
    state.pop("blocked_until", None)

    fresh.sort(key=lambda e: e["when"], reverse=True)
    for e in fresh:
        mark_seen(e["vid"])

    # accumulate for the daily digest, de-duplicated by video id
    known = {p["link"] for p in pending}
    pending += [{"channel": e["channel"], "title": e["title"], "link": e["link"],
                 "published": e["published"]} for e in fresh if e["link"] not in known]
    pending = pending[-200:]

    # A longer archive than `pending`, which the digest empties every evening: Bruno searches
    # the subscriptions by topic (the owner, 2026-10-30 — searching all of YouTube "буде багато
    # трешу", so his own 600 channels are the filter). Append-only, trimmed by age on write.
    if fresh:
        update_archive(STATE.parent / "youtube-archive.jsonl", fresh)
    if DRAIN:
        drained, pending = pending, []
    STATE.parent.mkdir(parents=True, exist_ok=True)
    # a blocked drain polled nothing, so it has no evidence the block ended — keep it
    atomic_write_text(STATE, json.dumps({"seen": trim_seen(seen_order, SEEN_CAP),
                                         "resolved": resolved, "pending": pending,
                                         "cursor": cursor, "checked_channels": len(ordered),
                                         **({"blocked_until": blocked_until} if blocked else {}),
                                         "checked": datetime.now().isoformat(timespec="seconds")},
                                        ensure_ascii=False, indent=1))

    if DRAIN:
        # keep a copy so "send it again" never has to re-poll the channels
        if drained:
            (STATE.parent / "youtube-last-digest.json").write_text(
                json.dumps({"drained_at": datetime.now().isoformat(timespec="seconds"),
                            "items": drained}, ensure_ascii=False, indent=1), encoding="utf-8")
        if not drained:
            out(ok=True, severity="quiet", value={"new": 0, "items": []},
                text="YouTube: нових відео немає")
        lines = [f"YouTube: {len(drained)} нових відео з минулого дайджесту"]
        for e in drained:
            lines.append(f"  • {e['channel']}: {e['title']}\n    {e['link']}")
        out(ok=not broken, severity="info",
            value={"new": len(drained), "items": drained, "errors": broken},
            text="\n".join(lines))

    if not fresh:
        text = "YouTube: нових відео немає"
        if broken:
            text += "\n  ! " + "; ".join(broken)
        out(ok=not broken, severity="quiet", value={"new": 0, "errors": broken}, text=text)

    lines = [f"YouTube: {len(fresh)} нових відео"]
    for e in fresh[:MAX_SHOWN]:
        lines.append(f"  • {e['channel']}: {e['title']}\n    {e['link']}")
    if len(fresh) > MAX_SHOWN:
        lines.append(f"  … і ще {len(fresh) - MAX_SHOWN}")
    if broken:
        lines.append("  ! " + "; ".join(broken))

    out(ok=not broken, severity="info",
        value={"new": len(fresh),
               "items": [{"channel": e["channel"], "title": e["title"], "link": e["link"],
                          "published": e["published"]} for e in fresh[:20]],
               "errors": broken},
        text="\n".join(lines))


if __name__ == "__main__":
    main()
