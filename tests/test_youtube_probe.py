"""t1044 — the youtube probe must trim its seen-set by recency (not lexicographically,
which evicts recently-seen ids and re-reports their videos) and survive a torn state file."""
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "status" / "probes"))

yt = importlib.import_module("youtube")


def test_trim_keeps_newest_not_lexicographic():
    """TC1: ids seen last must survive the cap even when they sort lowest."""
    order = ["zz1", "yy2", "-a3", "0b4", "_c5"]      # newest three sort below the oldest two
    assert yt.trim_seen(order, cap=3) == ["-a3", "0b4", "_c5"]


def test_load_state_survives_corrupt_file(tmp_path):
    """TC2: a kill mid-write leaves truncated JSON — the probe must start fresh, not die."""
    f = tmp_path / "youtube.json"
    f.write_text('{"seen": ["a", "b"', encoding="utf-8")
    assert yt.load_state(f) == {}
    assert yt.load_state(tmp_path / "missing.json") == {}


def test_trim_dedup_keeps_latest_occurrence():
    """TC3: a re-seen id counts as fresh — its newest position decides survival."""
    order = ["a", "b", "c", "a"]
    assert yt.trim_seen(order, cap=2) == ["c", "a"]


# t1191 — the archive is the one file in the probe still rewritten with a bare write_text;
# a power cut mid-write loses the 45-day history the feeds cannot give back.
import json
from datetime import datetime, timedelta, timezone


def _entry(link, when=None):
    when = when or (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    return {"channel": "к", "title": "т", "link": link, "published": when}


def test_archive_write_is_atomic(tmp_path, monkeypatch):
    """t1191 TC1: the archive is written through atomic_write_text, never a bare
    write_text — a kill mid-write must leave the old file, not a torn one."""
    calls = []

    def record(target, text, encoding="utf-8"):
        calls.append(Path(target))
        Path(target).write_text(text, encoding=encoding)

    monkeypatch.setattr(yt, "atomic_write_text", record)
    archive = tmp_path / "youtube-archive.jsonl"
    yt.update_archive(archive, [_entry("L1")])
    assert calls == [archive]
    assert json.loads(archive.read_text(encoding="utf-8").splitlines()[0])["link"] == "L1"


def test_archive_merges_dedupes_and_trims_by_age(tmp_path):
    """t1191 TC2: old records fall off, a fresh link already present is not duplicated,
    the rest survive the rewrite."""
    archive = tmp_path / "youtube-archive.jsonl"
    old = _entry("Lold", "2020-01-01T00:00:00+00:00")
    kept = _entry("Lkept")
    archive.write_text(json.dumps(old) + "\n" + json.dumps(kept) + "\n", encoding="utf-8")
    yt.update_archive(archive, [_entry("Lkept"), _entry("Lnew")])
    links = [json.loads(l)["link"] for l in archive.read_text(encoding="utf-8").splitlines()]
    assert links == ["Lkept", "Lnew"]


def test_archive_update_is_locked(tmp_path, monkeypatch):
    """t1191 TC3: the read-modify-write holds locked(archive), so two overlapping writers
    serialize instead of silently dropping each other's records."""
    used = []

    class FakeLock:
        def __init__(self, target):
            used.append(Path(target))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(yt, "locked", FakeLock)
    archive = tmp_path / "youtube-archive.jsonl"
    yt.update_archive(archive, [_entry("L1")])
    assert used == [archive]


# --- t1221: the panel's per-channel off switch reaches the polling list -------------------

def test_off_channel_is_not_polled():
    """TC1/TC2: {"off": true} excludes a channel; false or absent keeps it."""
    channels = [{"name": "a", "id": "UC1", "off": True},
                {"name": "b", "id": "UC2", "off": False},
                {"name": "c", "id": "UC3"}]
    assert [c["name"] for c in yt.active_channels(channels)] == ["b", "c"]


def test_main_routes_channels_through_the_switch():
    """TC3: the filter must sit on main()'s loading path, or the switch stays decorative."""
    import inspect
    src = inspect.getsource(yt.main)
    assert "active_channels" in src


# t1276 — Atom feed text is XML-escaped; titles/authors must be unescaped before they are
# stored in the archive, spoken by the synthesizer, or matched by Bruno's search.
ENTRY_ESCAPED = """<entry>
  <yt:videoId>abc123DEF45</yt:videoId>
  <title>A &amp; B &#39;quoted&#39;</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=abc123DEF45"/>
  <author><name>Space &amp; Rockets</name></author>
  <published>2026-11-28T06:00:00+00:00</published>
</entry>"""


def test_entries_unescape_title_and_author():
    e = yt.entries(ENTRY_ESCAPED)[0]
    assert e["title"] == "A & B 'quoted'"
    assert e["author"] == "Space & Rockets"


def test_entries_plain_title_unchanged():
    plain = ENTRY_ESCAPED.replace("A &amp; B &#39;quoted&#39;", "Просто назва")
    e = yt.entries(plain)[0]
    assert e["title"] == "Просто назва"
    assert e["vid"] == "abc123DEF45"


# --- t1304: the whole read-modify-write of STATE runs under locked(STATE) ------------------

def test_main_holds_the_state_lock_across_the_read_modify_write(tmp_path, monkeypatch):
    """TC1: the lock is taken before load_state and still held at the final write —
    without it an overlapping --drain and poll keep only the later read's view."""
    events = []

    class RecLock:
        def __init__(self, target):
            events.append(("lock-new", Path(target).name))
        def __enter__(self):
            events.append(("lock-enter",))
            return self
        def __exit__(self, *a):
            events.append(("lock-exit",))
            return False

    real_load = yt.load_state
    state_file = tmp_path / "youtube.json"

    def fake_conf(key, default=None):
        if key == "probes.youtube.channels":
            return [{"name": "тест", "id": "UC123"}]
        return default

    monkeypatch.setattr(yt, "STATE", state_file)
    monkeypatch.setattr(yt, "conf", fake_conf)
    monkeypatch.setattr(yt, "locked", RecLock)
    monkeypatch.setattr(yt, "load_state",
                        lambda f: (events.append(("read",)), real_load(f))[1])
    monkeypatch.setattr(yt, "fetch", lambda url: "")
    monkeypatch.setattr(yt, "entries", lambda xml: [])
    monkeypatch.setattr(
        yt, "atomic_write_text",
        lambda target, text, encoding="utf-8":
            (events.append(("write", Path(target).name)),
             Path(target).write_text(text, encoding=encoding))[1])

    try:
        yt.main()
    except SystemExit:
        pass

    assert ("lock-enter",) in events, "main() не бере замок стану"
    enter = events.index(("lock-enter",))
    assert ("read",) in events and events.index(("read",)) > enter, \
        "стан читається до замка"
    writes = [i for i, e in enumerate(events) if e[0] == "write" and e[1] == "youtube.json"]
    assert writes, "стан не записано — тест не дійшов до кінця main()"
    exits = [i for i, e in enumerate(events) if e == ("lock-exit",)]
    assert not exits or min(exits) > max(writes), "замок відпущено до запису стану"


# --- t1326: --drain during an active block drains the local pending, polls nothing --------

def _blocked_drain_setup(tmp_path, monkeypatch, pending):
    """Common harness: blocked_until in the future, DRAIN on, network forbidden."""
    state_file = tmp_path / "youtube.json"
    until = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    state_file.write_text(json.dumps({"blocked_until": until, "pending": pending,
                                      "seen": [], "cursor": 0}), encoding="utf-8")

    def fake_conf(key, default=None):
        if key == "probes.youtube.channels":
            # enough channels that a re-poll's failures cross the ≥80% breaker threshold
            return [{"name": f"к{i}", "id": f"UC{i:03}"} for i in range(5)]
        return default

    def no_network(url, timeout=20):
        raise AssertionError("мережа під час блокування: " + url)

    monkeypatch.setattr(yt, "STATE", state_file)
    monkeypatch.setattr(yt, "conf", fake_conf)
    monkeypatch.setattr(yt, "DRAIN", True)
    monkeypatch.setattr(yt, "fetch", no_network)
    return state_file, until


def test_drain_during_block_drains_pending_without_polling(tmp_path, monkeypatch, capsys):
    """TC1: the digest is local data — a blocked drain must still deliver it."""
    pending = [{"channel": "к", "title": "т", "link": "L1", "published": "2026-12-08T10:00:00+00:00"}]
    state_file, _ = _blocked_drain_setup(tmp_path, monkeypatch, pending)

    try:
        yt.main()
    except SystemExit:
        pass
    rec = json.loads(capsys.readouterr().out)
    assert rec["value"]["new"] == 1, "блокування з'їло дайджест — pending не віддано"
    assert rec["value"]["items"][0]["link"] == "L1"
    saved = json.loads(state_file.read_text(encoding="utf-8"))
    assert saved.get("pending") == [], "pending не очищено після зливу"


def test_drain_during_block_keeps_blocked_until(tmp_path, monkeypatch, capsys):
    """TC2: a drain that polled nothing has no evidence the block ended — keep it."""
    state_file, until = _blocked_drain_setup(tmp_path, monkeypatch, [])
    try:
        yt.main()
    except SystemExit:
        pass
    capsys.readouterr()
    saved = json.loads(state_file.read_text(encoding="utf-8"))
    assert saved.get("blocked_until") == until, "злив без опитування зняв блокування"


def test_drain_during_block_empty_pending_is_quiet(tmp_path, monkeypatch, capsys):
    """TC3 edge: nothing accumulated — a quiet «немає», and still no network."""
    _blocked_drain_setup(tmp_path, monkeypatch, [])
    try:
        yt.main()
    except SystemExit:
        pass
    rec = json.loads(capsys.readouterr().out)
    assert rec["value"]["new"] == 0
    assert rec["severity"] == "quiet"
