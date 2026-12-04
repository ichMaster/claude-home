"""t1308 — transcripts carry UTC timestamps; the day's tokens are bucketed by LOCAL day.

The probe is a script; main() is guarded, so the import is side-effect-free and the
pipeline runs against a tmp transcript directory with the provider API stubbed out.
"""
import importlib
import json
from datetime import timedelta, timezone

import pytest

usage = importlib.import_module("status.probes.usage")

KYIV_WINTER = timezone(timedelta(hours=2))


def test_local_day_converts_utc_to_local():
    """TC1: 23:30Z on the 3rd is already the 4th in Kyiv winter time."""
    assert usage.local_day("2026-12-03T23:30:00Z", KYIV_WINTER) == "2026-12-04"
    assert usage.local_day("2026-12-03T12:00:00Z", KYIV_WINTER) == "2026-12-03"


def test_local_day_malformed_timestamp_is_not_a_crash():
    """TC3: garbage in, no day out — the record just fails the day filter."""
    assert usage.local_day("", KYIV_WINTER) == ""
    assert usage.local_day("вчора", KYIV_WINTER) == ""


def rec(ts, out_tokens):
    return json.dumps({"timestamp": ts, "message": {
        "model": "claude-fable-5", "usage": {"input_tokens": 1, "output_tokens": out_tokens}}})


def test_after_midnight_tokens_count_for_the_local_day(monkeypatch, tmp_path, capsys):
    """TC2: a 23:30Z record belongs to the NEXT local day; a noon record does not."""
    tr = tmp_path / "transcripts"
    tr.mkdir()
    (tr / "s1.jsonl").write_text(
        rec("2026-12-03T23:30:00Z", 111) + "\n" + rec("2026-12-03T12:00:00Z", 999) + "\n",
        encoding="utf-8")
    monkeypatch.setattr(usage, "DAY", "2026-12-04")
    monkeypatch.setattr(usage, "LOCAL_TZ", KYIV_WINTER)
    monkeypatch.setattr(usage, "path", lambda key: {
        "paths.transcripts": tr, "usage.voice_log": tmp_path / "no-voice.jsonl"}[key])
    monkeypatch.setattr(usage.voice_api, "collect", lambda fresh=False: {
        "elevenlabs": {"error": "stub"}, "deepgram": {"error": "stub"}})
    usage.main()
    got = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert got["value"]["tokens"]["out"] == 111, \
        "токени після опівночі за місцевим часом випали з доби"
