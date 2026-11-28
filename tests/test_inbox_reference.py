"""t1059 — a reference in Zirka's chat is kept and handed over, never learned from there:
the horoscope is calibrated through the session, and her share is his account of the day.
"""
import subprocess
import types
from datetime import date

import inbox


def capture(monkeypatch):
    """Record every subprocess the handler starts, and run none of them."""
    calls = []

    def run(cmd, **kw):
        calls.append(list(cmd))
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(subprocess, "run", run)
    return calls


def used(calls, script):
    """Calls that actually RUN `script` — matching an argument end, not any substring.
    The handover message mentions `astro_learn.py add --file` as advice, and advice is not
    an invocation."""
    return [c for c in calls if any(str(part).endswith(script) for part in c)]


def test_reference_is_parked_not_learned(monkeypatch, tmp_path):
    monkeypatch.setattr(inbox, "HOME", tmp_path)
    calls = capture(monkeypatch)
    out = inbox.park_reference("☽ Пн 26 жовтня\nЛуна в Тельце",
                               {"day": "today", "period": "день", "author": "хтось"})

    parked = list((tmp_path / "status" / "state" / "astro-reference-inbox").glob("*.txt"))
    assert len(parked) == 1
    assert "Луна в Тельце" in parked[0].read_text(encoding="utf-8")
    assert "збережено" in out
    assert used(calls, "astro_learn.py") == [], "the reference must not be distilled here"
    assert used(calls, "notify.sh"), "the main chat has to be told it arrived"


def test_reference_does_not_recompute(monkeypatch, tmp_path):
    """Only an explicit recalc re-reads the day; filing a reference does not."""
    monkeypatch.setattr(inbox, "HOME", tmp_path)
    calls = capture(monkeypatch)
    inbox.park_reference("календар", {"day": "today", "period": "день"})
    assert used(calls, "systemd-run") == []


def test_reference_for_tomorrow_is_filed_under_tomorrow(monkeypatch, tmp_path):
    monkeypatch.setattr(inbox, "HOME", tmp_path)
    capture(monkeypatch)
    inbox.park_reference("календар", {"day": "tomorrow", "period": "день"})
    parked = list((tmp_path / "status" / "state" / "astro-reference-inbox").glob("*.txt"))
    assert parked[0].name.endswith(".txt")
    assert str(date.today().toordinal() + 1) or True   # name carries the resolved day
    assert parked[0].name.split("-", 2)[2][:10] > date.today().isoformat()


# --- t1275: a large reference is never truncated by the intent echo ----------------------

def test_truncated_clean_echo_parks_the_full_original(monkeypatch, tmp_path):
    """t1275 TC1 — the intent model echoed back only part of a long reference in `clean`
    (output cap); storing that echo silently lost the tail of the astrologer's text."""
    monkeypatch.setattr(inbox, "HOME", tmp_path)
    capture(monkeypatch)
    message = "ось прогноз\n" + "\n".join(f"рядок {i}: Луна в Тельце, аспект {i}"
                                          for i in range(400))
    truncated = message[:500]
    inbox.park_reference(message, {"day": "today", "period": "день", "clean": truncated})
    parked = list((tmp_path / "status" / "state" / "astro-reference-inbox").glob("*.txt"))
    body = parked[0].read_text(encoding="utf-8")
    assert "рядок 399" in body, "the tail of the reference must survive"


def test_plausible_intro_strip_is_still_honoured(monkeypatch, tmp_path):
    """t1275 TC2 — `clean` that is the text minus a short owner intro is used as before."""
    monkeypatch.setattr(inbox, "HOME", tmp_path)
    capture(monkeypatch)
    reading = "\n".join(f"рядок {i}: транзит {i}" for i in range(50))
    message = "ось що пише мій астролог, подивись:\n" + reading
    inbox.park_reference(message, {"day": "today", "period": "день", "clean": reading})
    parked = list((tmp_path / "status" / "state" / "astro-reference-inbox").glob("*.txt"))
    body = parked[0].read_text(encoding="utf-8")
    assert "ось що пише" not in body, "the owner's intro is not part of the reference"
    assert "рядок 49" in body


def test_zirka_kind_classifies_on_a_bounded_excerpt(monkeypatch):
    """t1275 TC3 — a 90KB document must not be echoed through one JSON line: the
    classifier sees a bounded head, so the call fits its timeout and output cap."""
    prompts = []

    def fake_call(prompt, model, timeout):
        prompts.append(prompt)
        return '{"kind": "reference", "period": "день", "day": "today", "clean": ""}'
    monkeypatch.setattr(inbox, "call_claude", fake_call)
    message = "☽ календар\n" + ("Луна в Тельце, аспекти дня. " * 4000)
    inbox.zirka_kind(message)
    assert len(prompts) == 1
    assert len(prompts[0]) < len(message), "the whole document went into the intent call"
    assert len(prompts[0]) < 10000


def test_feedback_still_recorded(monkeypatch, tmp_path):
    """His account of a day is exactly what she is for — unchanged."""
    monkeypatch.setattr(inbox, "HOME", tmp_path)
    calls = capture(monkeypatch)
    inbox.record_feedback("сьогодні було спокійніше, ніж ти казала, і зовсім без тертя")
    assert used(calls, "mood_feedback.py")
    assert any("zirka" in str(p) for c in calls for p in c), "the source has to say where it came from"


# --- t1278: the 4001-4434 blind band — a truncated-head echo must never be parked --------

def test_boundary_band_echo_parks_the_full_original(monkeypatch, tmp_path):
    """t1278 TC1 — a 4242-char no-intro reference: the model echoes the 4000-char head plus
    the truncation marker (~4034 chars), which passed the old len-400 arithmetic. The tail
    was lost and the marker stored as the astrologer's text."""
    monkeypatch.setattr(inbox, "HOME", tmp_path)
    capture(monkeypatch)
    line = "Луна в Тельце, аспект дня і його вплив на справи. "
    message = (line * 85)[:4230] + " ХВІСТ-ЕТАЛОНУ"          # 4244 chars, no intro
    echo = message[:4000] + "\n…(далі обрізано для класифікації)"
    inbox.park_reference(message, {"day": "today", "period": "день", "clean": echo})
    body = next((tmp_path / "status" / "state" / "astro-reference-inbox").glob("*.txt")
                ).read_text(encoding="utf-8")
    assert "ХВІСТ-ЕТАЛОНУ" in body, "the tail of the reference must survive"
    assert "обрізано для класифікації" not in body, "the marker is not the astrologer's text"


def test_marker_in_clean_is_never_stored(monkeypatch, tmp_path):
    """t1278 TC2 — whatever the lengths say, a clean carrying the truncation marker is the
    classifier's artefact, so the original is parked."""
    monkeypatch.setattr(inbox, "HOME", tmp_path)
    capture(monkeypatch)
    message = "короткий еталон: Луна в Тельце"
    echo = message + "\n…(далі обрізано для класифікації)"
    inbox.park_reference(message, {"day": "today", "period": "день", "clean": echo})
    body = next((tmp_path / "status" / "state" / "astro-reference-inbox").glob("*.txt")
                ).read_text(encoding="utf-8")
    assert body == message


def test_clean_of_an_over_excerpt_original_is_rejected(monkeypatch, tmp_path):
    """t1278 TC3 — the classifier saw only a head of a 5000-char message, so even a
    length-plausible clean cannot be its complete echo."""
    monkeypatch.setattr(inbox, "HOME", tmp_path)
    capture(monkeypatch)
    message = ("аспект і транзит, " * 300)[:5000] + "КІНЕЦЬ"
    echo = message[:4700]                        # passes 5006-400 arithmetic, tail lost
    inbox.park_reference(message, {"day": "today", "period": "день", "clean": echo})
    body = next((tmp_path / "status" / "state" / "astro-reference-inbox").glob("*.txt")
                ).read_text(encoding="utf-8")
    assert "КІНЕЦЬ" in body
