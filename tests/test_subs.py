"""t1040: subscription diff — pure, no OAuth, no network."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "youtube_subs", Path(__file__).resolve().parents[1] / "status" / "tools" / "youtube_subs.py")
subs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(subs)


def test_new_channel_detected():
    stored = {"UC_a", "UC_b"}
    fetched = [{"id": "UC_a", "name": "A"}, {"id": "UC_b", "name": "B"},
               {"id": "UC_c", "name": "C"}]
    new, removed = subs.diff_subs(stored, fetched)
    assert [n["id"] for n in new] == ["UC_c"]
    assert removed == []


def test_removed_channel_reported_not_deleted():
    stored = {"UC_a", "UC_b"}
    fetched = [{"id": "UC_a", "name": "A"}]
    new, removed = subs.diff_subs(stored, fetched)
    assert new == []
    assert removed == ["UC_b"]


def test_no_changes():
    stored = {"UC_a"}
    fetched = [{"id": "UC_a", "name": "A"}]
    new, removed = subs.diff_subs(stored, fetched)
    assert new == [] and removed == []


def test_append_channels_reads_under_the_lock(tmp_path, monkeypatch):
    """t1318 (regression): config.local.json has five writers sharing an advisory flock;
    a change another locked writer lands just before append_channels acquires the lock
    must survive, which requires the read to happen inside the lock."""
    import contextlib
    import json

    cfg = tmp_path / "config.local.json"
    cfg.write_text(json.dumps(
        {"probes": {"youtube": {"channels": [{"name": "A", "id": "UC_a"}]}}}),
        encoding="utf-8")
    monkeypatch.setattr(subs, "path", lambda key, default=None: tmp_path)

    @contextlib.contextmanager
    def panel_writes_just_before_us(target):
        # models the panel's locked save completing the instant before we get the lock
        data = json.loads(cfg.read_text(encoding="utf-8"))
        data["panel_marker"] = True
        cfg.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        yield

    monkeypatch.setattr(subs, "locked", panel_writes_just_before_us, raising=False)
    subs.append_channels([{"id": "UC_new", "name": "New"}])

    data = json.loads(cfg.read_text(encoding="utf-8"))
    ids = {c["id"] for c in data["probes"]["youtube"]["channels"]}
    assert {"UC_a", "UC_new"} <= ids
    assert data.get("panel_marker") is True, \
        "the panel's just-before save was clobbered by an unlocked read-modify-write"
