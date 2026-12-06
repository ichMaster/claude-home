"""t1315 — backfill must merge the archive under the lock, not rewrite it from a pre-crawl
snapshot: a row the youtube probe appends during the multi-minute crawl (the probe merges
correctly, under the same lock) must survive backfill's final write.

Offline: fetch() and conf() are stubbed, the archive lives in tmp_path. The stubbed fetch
doubles as "the probe ran mid-crawl" by appending a row to the archive file before returning
its own feed.
"""
import json
import sys

import backfill_youtube as bf

FEED_XML = b"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>video B</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=BBB"/>
    <published>2026-12-01T10:00:00+00:00</published>
  </entry>
</feed>
"""

ROW_A = {"channel": "c0", "title": "video A",
         "link": "https://www.youtube.com/watch?v=AAA",
         "published": "2026-11-01T10:00:00+00:00"}
ROW_C = {"channel": "c2", "title": "video C",
         "link": "https://www.youtube.com/watch?v=CCC",
         "published": "2026-12-05T10:00:00+00:00"}


def run_main(tmp_path, monkeypatch, mid_crawl=None):
    archive = tmp_path / "youtube-archive.jsonl"
    archive.write_text(json.dumps(ROW_A, ensure_ascii=False) + "\n", encoding="utf-8")
    monkeypatch.setattr(bf, "ARCHIVE", archive)
    monkeypatch.setattr(bf, "STATE", tmp_path / "youtube.json")
    settings = {"probes.youtube.channels": [{"name": "c1", "id": "UC1"}],
                "probes.youtube.request_delay_sec": 0,
                "probes.youtube.workers": 1}
    monkeypatch.setattr(bf, "conf", lambda key, default=None: settings.get(key, default))

    def fake_fetch(url, delay):
        if mid_crawl:
            mid_crawl(archive)
        return FEED_XML

    monkeypatch.setattr(bf, "fetch", fake_fetch)
    monkeypatch.setattr(sys, "argv", ["backfill_youtube.py"])
    assert bf.main() == 0
    rows = [json.loads(line)
            for line in archive.read_text(encoding="utf-8").splitlines() if line.strip()]
    return rows


def append_row(archive, row):
    with open(archive, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def test_probe_row_appended_mid_crawl_survives(tmp_path, monkeypatch):
    """t1315 TC1 (regression): a row the probe adds during the crawl is not clobbered."""
    rows = run_main(tmp_path, monkeypatch,
                    mid_crawl=lambda archive: append_row(archive, ROW_C))
    links = {r["link"] for r in rows}
    assert ROW_C["link"] in links, "the probe's mid-crawl row was clobbered by the rewrite"
    assert links == {ROW_A["link"], ROW_C["link"], "https://www.youtube.com/watch?v=BBB"}


def test_merge_does_not_duplicate_a_row_the_probe_also_archived(tmp_path, monkeypatch):
    """t1315 TC2: a fetched video the probe archived mid-crawl ends up in the file once."""
    probe_b = {"channel": "c1", "title": "video B",
               "link": "https://www.youtube.com/watch?v=BBB",
               "published": "2026-12-01T10:00:00+00:00"}
    rows = run_main(tmp_path, monkeypatch,
                    mid_crawl=lambda archive: append_row(archive, probe_b))
    assert sum(1 for r in rows if r["link"] == probe_b["link"]) == 1
