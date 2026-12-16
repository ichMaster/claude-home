"""t1195 — his month and his year reach the day.

He publishes three horizons: an hourly calendar for the day, a month, and a year. Until now
only the day was read, so a Tuesday his own month calls one of its five events sounded like
any other Tuesday. The owner asked for both to be folded in (16 November): a concrete date
merges into that day's reading, a period is said at the end in his own style.

The division of labour is the standing one — the model reads his prose, arithmetic decides
what covers today. These tests are the arithmetic half, plus the shape of the reading.
"""
import json
from datetime import date

import pytest

import astro_learn
import mood2

DAY = date(2026, 11, 16)

# What a correct `wide` stage returns for a month and a year: one event dated today, one dated
# another day, one period holding over today, one that ended, one that has not begun, and one
# whose date cannot be read at all. Invented values — his texts never enter the repository.
ENTRIES = [
    {"scope": "місяць", "kind": "date", "from": "2026-11-16", "to": None, "weight": 4,
     "bodies": "Плутон", "meaning": "Велика задача, що вимагає самовіддачі.", "natal": None},
    {"scope": "місяць", "kind": "date", "from": "2026-11-20", "to": None, "weight": 4,
     "bodies": "Ліліт", "meaning": "Репутаційні ризики в професії.", "natal": None},
    {"scope": "місяць", "kind": "period", "from": "2026-11-01", "to": "2026-11-30",
     "weight": 3, "bodies": "Нептун", "meaning": "Мрії та натхнення.", "natal": None},
    {"scope": "рік", "kind": "period", "from": "2026-10-07", "to": "2026-11-12",
     "weight": 3, "bodies": "Венера", "meaning": "Давні бажання тягнуть назад.",
     "natal": None},
    {"scope": "рік", "kind": "period", "from": "2026-11-28", "to": "2026-12-19",
     "weight": 2, "bodies": "Уран", "meaning": "Прорив у технологіях.", "natal": None},
    {"scope": "рік", "kind": "period", "from": "коли вийде", "to": None, "weight": 5,
     "bodies": "Сатурн", "meaning": "Невідомо коли.", "natal": None},
]


# --- TC1: which reference covers a day -----------------------------------------------------

def test_covering_picks_the_month_and_the_year_of_that_day(monkeypatch):
    records = [
        {"day": "2026-11-01", "period": "місяць", "text": "листопад"},
        {"day": "2026-10-01", "period": "місяць", "text": "жовтень"},
        {"day": "2026-01-01", "period": "рік", "text": "2026"},
        {"day": "2025-01-01", "period": "рік", "text": "2025"},
        {"day": "2026-11-15", "period": "день", "text": "одна доба"},
    ]
    monkeypatch.setattr(astro_learn, "references", lambda day=None: records)
    assert astro_learn.covering(DAY) == {"місяць": "листопад", "рік": "2026"}
    assert astro_learn.covering(date(2026, 10, 5))["місяць"] == "жовтень"
    assert "місяць" not in astro_learn.covering(date(2026, 9, 5))
    assert astro_learn.covering(date(2025, 11, 5)) == {"рік": "2025"}


def test_covering_takes_the_latest_record_of_each_kind(monkeypatch):
    records = [
        {"day": "2026-11-01", "period": "місяць", "text": "перша версія"},
        {"day": "2026-11-01", "period": "місяць", "text": "виправлена"},
    ]
    monkeypatch.setattr(astro_learn, "references", lambda day=None: records)
    assert astro_learn.covering(DAY)["місяць"] == "виправлена"


# --- TC2, TC4: arithmetic decides what reaches the day --------------------------------------

def test_only_todays_date_and_a_holding_period_survive():
    out = mood2.wide_relevant(ENTRIES, DAY, cap=3)
    assert [e["bodies"] for e in out["day"]] == ["Плутон"]
    assert [e["bodies"] for e in out["period"]] == ["Нептун"]
    assert out["dropped"], "an unreadable date is reported, never guessed"


def test_a_period_is_capped_by_weight_and_the_rest_is_reported():
    many = [dict(ENTRIES[2], weight=w, bodies=f"Тіло{w}") for w in (1, 5, 3, 4, 2)]
    out = mood2.wide_relevant(many, DAY, cap=2)
    assert [e["bodies"] for e in out["period"]] == ["Тіло5", "Тіло4"]
    assert any("Тіло3" in d or "3" in d for d in out["dropped"]), out["dropped"]


def test_the_entries_get_ids_and_a_kind():
    out = mood2.wide_relevant(ENTRIES, DAY, cap=3)
    assert out["day"][0]["id"] == "w1" and out["day"][0]["kind"] == "wide"
    assert out["period"][0]["id"] == "w2" and out["period"][0]["kind"] == "period"


def test_a_wide_position_weighs_on_the_day():
    """TC3 — a dated monthly event is a position like any other."""
    out = mood2.wide_relevant(ENTRIES, DAY, cap=3)
    items = [{"id": "p1", "kind": "window", "from": "10:00", "to": "12:00", "weight": 1,
              "bodies": "Сатурн", "meaning": "Дрібниця.", "natal": None}] + out["day"]
    state = mood2.pressure(items)
    assert state["top"] == 4
    assert state["loud"] == ["w1"] and state["accent"] == ["w1"]
    assert "w1" in mood2.mandatory_ids(items)


# --- TC5, TC6: the ПЕРІОД part --------------------------------------------------------------

ITEMS = [{"id": "p1", "kind": "window", "from": "10:00", "to": "12:00", "weight": 3,
          "bodies": "Сатурн", "house": "7", "formula": "(☽9°♍△♄9°♉)",
          "meaning": "Тягне тиснути і доводити своє.", "natal": None, "span": None}]
WIDE = {"day": [], "period": [{"id": "w1", "kind": "period", "scope": "місяць",
                               "from": "2026-11-01", "to": "2026-11-30", "weight": 3,
                               "bodies": "Нептун", "meaning": "Мрії та натхнення.",
                               "natal": None}]}

READING = """ДЕНЬ
Доба одного вікна. [p1]

ПРОГНОЗ
зранку | Сатурн у домі себе — тягне тиснути й доводити своє [p1]

АКЦЕНТ
зранку | голосне в добі: впертість, що приймає себе за правоту [p1]

ДІЯ
Не плутай впертість із правотою. [p1]

ПЕРІОД
протягом усього листопада — Нептун тримає мрійливість і тягне до натхнення більше, ніж до справ [w1]

ОСНОВА
p1 10:00-12:00 ✤✤✤ (☽9°♍△♄9°♉) · w1 місяць Нептун
"""


def test_the_sections_are_six_and_the_period_is_last_spoken():
    assert mood2.SECTIONS == ("ДЕНЬ", "ПРОГНОЗ", "АКЦЕНТ", "ДІЯ", "ПЕРІОД", "ОСНОВА")
    assert mood2.check_reading(READING, ITEMS, None, WIDE) == []


def test_a_reading_without_the_period_part_is_caught():
    bad = READING.replace("ПЕРІОД", "ХТОЗНА")
    assert any("нема частини ПЕРІОД" in p
               for p in mood2.check_reading(bad, ITEMS, None, WIDE))


def test_a_period_that_was_never_said_is_caught():
    bad = READING.replace(
        "протягом усього листопада — Нептун тримає мрійливість і тягне до натхнення "
        "більше, ніж до справ [w1]", "нічого довгого зараз не тримається")
    problems = mood2.check_reading(bad, ITEMS, None, WIDE)
    assert any("ПЕРІОД" in p and "w1" in p for p in problems), problems


def test_a_figure_in_the_period_is_caught():
    bad = READING.replace("протягом усього листопада", "протягом з 1 до 30 листопада")
    problems = mood2.check_reading(bad, ITEMS, None, WIDE)
    assert any("цифр" in p for p in problems), problems


def test_a_day_with_no_period_still_has_the_part():
    """TC6 — the part stays, and says nothing is holding."""
    empty = {"day": [], "period": []}
    text = READING.replace(
        "протягом усього листопада — Нептун тримає мрійливість і тягне до натхнення "
        "більше, ніж до справ [w1]", "нічого довгого зараз не тримається")
    assert mood2.check_reading(text, ITEMS, None, empty) == []


def test_the_period_is_spoken_with_a_breath():
    said = mood2.voice_text(READING)
    assert "ПЕРІОД" not in said
    assert "протягом усього листопада" in said


# --- TC7: a body only the month carries -----------------------------------------------------

def test_a_body_of_the_month_may_be_named():
    assert not any("яких у добі немає" in p
                   for p in mood2.check_reading(READING, ITEMS, None, WIDE))


def test_a_body_of_the_month_that_never_sounds_is_reported():
    bad = READING.replace("Нептун тримає мрійливість і тягне", "щось тримає і тягне")
    problems = mood2.check_reading(bad, ITEMS, None, WIDE)
    assert any("яких у читанні немає" in p and "Нептун" in p for p in problems), problems


# --- TC8: one call a month, not thirty ------------------------------------------------------

def test_the_extraction_is_cached_by_the_text(monkeypatch, tmp_path):
    calls = []

    def fake_call(stage, prompt):
        calls.append(stage)
        return json.dumps(ENTRIES, ensure_ascii=False)

    monkeypatch.setattr(mood2, "call", fake_call)
    monkeypatch.setattr(mood2, "state_path", lambda key: tmp_path / f"v2-{key}")
    monkeypatch.setattr(astro_learn, "references",
                        lambda day=None: [{"day": "2026-11-01", "period": "місяць",
                                           "text": "листопад"}])
    first = mood2.wide_entries(DAY)
    second = mood2.wide_entries(DAY)
    assert calls == ["wide"], "the second run reads the cache"
    assert first == second


def test_a_changed_text_is_read_again(monkeypatch, tmp_path):
    calls = []
    texts = ["листопад"]

    def fake_call(stage, prompt):
        calls.append(stage)
        return json.dumps(ENTRIES, ensure_ascii=False)

    monkeypatch.setattr(mood2, "call", fake_call)
    monkeypatch.setattr(mood2, "state_path", lambda key: tmp_path / f"v2-{key}")
    monkeypatch.setattr(astro_learn, "references",
                        lambda day=None: [{"day": "2026-11-01", "period": "місяць",
                                           "text": texts[0]}])
    mood2.wide_entries(DAY)
    texts[0] = "листопад, виправлений"
    mood2.wide_entries(DAY)
    assert calls == ["wide", "wide"]


def test_no_reference_costs_no_call(monkeypatch, tmp_path):
    def fake_call(stage, prompt):                        # pragma: no cover - must not run
        raise AssertionError("a day with no month and no year must not pay for a call")

    monkeypatch.setattr(mood2, "call", fake_call)
    monkeypatch.setattr(mood2, "state_path", lambda key: tmp_path / f"v2-{key}")
    monkeypatch.setattr(astro_learn, "references", lambda day=None: [])
    assert mood2.wide_entries(DAY) == []


# --- a natal block belongs to the period above it -------------------------------------------
# Measured on his real November: the cap of three went to Pluto, Pluto's own natal block and
# Uranus, so six other bodies of the month were never said.

PAIR = [
    {"scope": "місяць", "kind": "period", "from": "2026-11-01", "to": "2026-11-30",
     "weight": 3, "bodies": "Плутон", "meaning": "Надзадачі, що вимагають самовіддачі.",
     "natal": None},
    {"scope": "місяць", "kind": "period", "from": "2026-11-01", "to": "2026-11-30",
     "weight": 3, "bodies": "Плутон", "meaning": "Пристрасть ламає звичні шаблони.",
     "natal": "Венера(-)"},
    {"scope": "місяць", "kind": "period", "from": "2026-11-01", "to": "2026-11-30",
     "weight": 2, "bodies": "Уран", "meaning": "Нові інструменти епохи.", "natal": None},
    {"scope": "місяць", "kind": "period", "from": "2026-11-01", "to": "2026-11-30",
     "weight": 2, "bodies": "Сатурн", "meaning": "Тиск брати довгі зобов'язання.",
     "natal": None},
]


def test_a_natal_block_does_not_eat_a_slot():
    out = mood2.wide_relevant(PAIR, DAY, cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Плутон", "Уран", "Сатурн"]


def test_the_merged_period_keeps_both_meanings_and_the_natal_hit():
    out = mood2.wide_relevant(PAIR, DAY, cap=3)
    pluto = out["period"][0]
    assert "самовіддачі" in pluto["meaning"] and "шаблони" in pluto["meaning"]
    assert pluto["natal"] == "Венера(-)"


def test_two_natal_hits_under_one_period_are_both_named():
    pair = PAIR[:2] + [dict(PAIR[1], natal="Місяць(+)", meaning="Стабільність у почуттях.")]
    out = mood2.wide_relevant(pair, DAY, cap=3)
    assert out["period"][0]["natal"] == "Венера(-), Місяць(+)"
    assert len(out["period"]) == 1


# --- t1197: an empty extraction must not be cached for the month ----------------------------
# One transient flake — the array wrapped in an object, or a bare [] — used to be written to
# the cache under the hash of his unchanging texts, so every later morning served the empty
# answer with no model call and no note: a month of readings silently without its horizon.

def test_a_wrapped_answer_is_unwrapped(monkeypatch, tmp_path):
    """TC1 — the regression: {"entries": [...]} is the array, not an empty day."""
    monkeypatch.setattr(mood2, "call", lambda stage, prompt:
                        json.dumps({"entries": ENTRIES}, ensure_ascii=False))
    monkeypatch.setattr(mood2, "state_path", lambda key: tmp_path / f"v2-{key}")
    monkeypatch.setattr(astro_learn, "references",
                        lambda day=None: [{"day": "2026-11-01", "period": "місяць",
                                           "text": "листопад"}])
    assert mood2.wide_entries(DAY) == ENTRIES


def test_an_empty_answer_is_not_cached(monkeypatch, tmp_path):
    """TC2 — the regression: an empty extraction is retried next run, never remembered."""
    answers = ["[]", json.dumps(ENTRIES, ensure_ascii=False)]
    calls = []

    def fake_call(stage, prompt):
        calls.append(stage)
        return answers.pop(0)

    monkeypatch.setattr(mood2, "call", fake_call)
    monkeypatch.setattr(mood2, "state_path", lambda key: tmp_path / f"v2-{key}")
    monkeypatch.setattr(astro_learn, "references",
                        lambda day=None: [{"day": "2026-11-01", "period": "місяць",
                                           "text": "листопад"}])
    assert mood2.wide_entries(DAY) == []
    assert mood2.wide_entries(DAY) == ENTRIES
    assert calls == ["wide", "wide"], "the empty first answer must not come back from cache"


# --- t1282: an extraction with no usable entry is a flake like the empty one ----------------
# wide.md tells the model to set from/to null for unreadable spans, and wide_relevant()
# drops such entries with a journal-only note — so a non-empty but all-unusable answer,
# cached under the month's unchanging hash, silenced the horizon for the rest of the month.

UNUSABLE = [
    {"scope": "місяць", "kind": "period", "from": None, "to": None, "weight": 3,
     "bodies": "Нептун", "meaning": "Відрізок зрозуміти неможливо.", "natal": None},
    {"scope": "рік", "kind": "дата", "from": "2026-11-16", "to": None, "weight": 4,
     "bodies": "Плутон", "meaning": "Вид не з контракту.", "natal": None},
]


def test_an_all_unusable_answer_is_not_cached(monkeypatch, tmp_path):
    """TC1 — the regression: a garbage extraction is retried next run, never remembered."""
    answers = [json.dumps(UNUSABLE, ensure_ascii=False),
               json.dumps(ENTRIES, ensure_ascii=False)]
    calls = []

    def fake_call(stage, prompt):
        calls.append(stage)
        return answers.pop(0)

    monkeypatch.setattr(mood2, "call", fake_call)
    monkeypatch.setattr(mood2, "state_path", lambda key: tmp_path / f"v2-{key}")
    monkeypatch.setattr(astro_learn, "references",
                        lambda day=None: [{"day": "2026-11-01", "period": "місяць",
                                           "text": "листопад"}])
    assert mood2.wide_entries(DAY) == UNUSABLE
    assert mood2.wide_entries(DAY) == ENTRIES
    assert calls == ["wide", "wide"], "the unusable answer must not come back from cache"


# --- t1311: a year-crossing period arrives inverted and must not vanish ---------------------
# wide.md dates both ends of a month entry with the month header's year, so his December
# span ending in January extracts as from=2026-12-25, to=2026-01-05 — and an inverted pair
# used to fail the containment check for every possible day with nothing in `dropped`.

def test_a_year_crossing_period_reaches_december_and_january():
    span = {"scope": "місяць", "kind": "period", "from": "2026-12-25", "to": "2026-01-05",
            "weight": 3, "bodies": "Марс", "meaning": "Злам року.", "natal": None}
    out = mood2.wide_relevant([span], date(2026, 12, 28), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Марс"]
    assert out["period"][0]["to"] == "2027-01-05", "the end belongs to the next year"
    assert not out["dropped"]

    out = mood2.wide_relevant([span], date(2027, 1, 2), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Марс"], "the January tail is covered too"

    out = mood2.wide_relevant([span], date(2026, 11, 30), cap=3)
    assert out["period"] == [] and not out["dropped"], "a day outside simply is not covered"


def test_an_unrepairable_inverted_period_is_reported_not_lost():
    bad = {"scope": "місяць", "kind": "period", "from": "2026-12-25", "to": "2024-03-01",
           "weight": 3, "bodies": "Хаос", "meaning": "Переплутано.", "natal": None}
    out = mood2.wide_relevant([bad], date(2026, 12, 28), cap=3)
    assert out["period"] == []
    assert any("Хаос" in d for d in out["dropped"]), "never silently thrown away (t1156)"


# --- t1320: the mirror case — a January text carrying a span that started in December -------
# wide.md dates both ends with the header's year, so «с 28 декабря — 10 января» in a
# January 2027 monthly extracts as from=2027-12-28, to=2027-01-10. The t1311 repair only
# bumped `to` forward (→ 2028), so the span was accepted, contained no real day, and the
# astrologer's background vanished from every January morning with nothing in `dropped`.

def test_a_january_text_carrying_a_december_started_span_is_repaired_backwards():
    span = {"scope": "місяць", "kind": "period", "from": "2027-12-28", "to": "2027-01-10",
            "weight": 4, "bodies": "Сатурн", "meaning": "Фон із грудня.", "natal": None}
    out = mood2.wide_relevant([span], date(2027, 1, 5), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Сатурн"], \
        "the January text's December-started background must reach the reading"
    assert out["period"][0]["from"] == "2026-12-28", "the start belongs to the previous year"
    assert not out["dropped"]

    out = mood2.wide_relevant([span], date(2027, 1, 20), cap=3)
    assert out["period"] == [] and not out["dropped"], \
        "a day after the span's end simply is not covered"


def test_an_unrepairable_backward_span_is_reported_not_lost():
    bad = {"scope": "місяць", "kind": "period", "from": "2027-12-28", "to": "2025-01-10",
           "weight": 3, "bodies": "Хаос", "meaning": "Переплутано.", "natal": None}
    out = mood2.wide_relevant([bad], date(2025, 1, 5), cap=3)
    assert out["period"] == []
    assert any("Хаос" in d for d in out["dropped"]), "never silently thrown away (t1156)"


# --- t1321: a YEAR text's span always starts in its header year, so the repair there is ------
# forward-only. The t1320 backward branch keyed on the reading day's (year, month) matching
# `to` — true for any January day reading the 2027 year text, which covering() matches by
# year alone — and rewrote «з жовтня до січня» (from=2027-10-01, to=2027-01-31) into
# 2026-10-01..2027-01-31: a background nine months in the future, spoken every January
# morning, with nothing in `dropped`.

def test_a_year_scope_span_is_never_repaired_backwards():
    span = {"scope": "рік", "kind": "period", "from": "2027-10-01", "to": "2027-01-31",
            "weight": 4, "bodies": "Плутон", "meaning": "Фон кінця року.", "natal": None}
    out = mood2.wide_relevant([span], date(2027, 1, 10), cap=3)
    assert out["period"] == [], \
        "an October-to-January year-text background must not be read in the preceding January"
    assert not out["dropped"], "the span is repaired forward, not dropped"


def test_a_year_scope_span_repaired_forward_still_covers_its_real_window():
    span = {"scope": "рік", "kind": "period", "from": "2027-10-01", "to": "2027-01-31",
            "weight": 4, "bodies": "Плутон", "meaning": "Фон кінця року.", "natal": None}
    out = mood2.wide_relevant([span], date(2027, 11, 10), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Плутон"]
    assert out["period"][0]["to"] == "2028-01-31", "the end belongs to the next year"


# --- t1344: a span inverted inside one month is a plain swap, not a year-crossing ------------

def test_a_same_month_inverted_span_is_swapped_and_covers_its_day():
    """TC1 — the regression: the forward bump lost the covering background silently."""
    span = {"scope": "місяць", "kind": "period", "from": "2026-11-20", "to": "2026-11-10",
            "weight": 4, "bodies": "Венера", "meaning": "Переплутані межі.", "natal": None}
    out = mood2.wide_relevant([span], date(2026, 11, 15), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Венера"]
    assert out["period"][0]["from"] == "2026-11-10"
    assert out["period"][0]["to"] == "2026-11-20"
    assert not out["dropped"]


def test_a_same_month_inverted_span_does_not_become_a_year_long_period():
    """TC2 — a day after the true end used to be covered by a bogus 12-month span."""
    span = {"scope": "місяць", "kind": "period", "from": "2026-11-20", "to": "2026-11-10",
            "weight": 4, "bodies": "Венера", "meaning": "Переплутані межі.", "natal": None}
    out = mood2.wide_relevant([span], date(2026, 11, 25), cap=3)
    assert out["period"] == []
    assert not out["dropped"], "a day outside the swapped bounds simply is not covered"


# --- t1347: the t1344 swap must not touch рік scope — there the repair is forward-only ------
# (t1321). A year text's «з 20 листопада до 10 листопада» extracts as from=2027-11-20,
# to=2027-11-10 — same (year, month), inverted — and the swap minted a bogus 10-day window:
# the real Nov→Nov year background vanished silently, and a day before its start was covered.

def test_a_year_scope_same_month_inversion_is_bumped_forward_not_swapped():
    """TC1 — the regression: the swap silently lost the covering year background."""
    span = {"scope": "рік", "kind": "period", "from": "2027-11-20", "to": "2027-11-10",
            "weight": 4, "bodies": "Нептун", "meaning": "Річний фон.", "natal": None}
    out = mood2.wide_relevant([span], date(2027, 12, 10), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Нептун"], \
        "a day inside the real Nov→Nov window must be covered"
    assert out["period"][0]["to"] == "2028-11-10", "the end belongs to the next year"
    assert not out["dropped"]


def test_a_year_scope_same_month_inversion_does_not_cover_the_bogus_window():
    """TC2 — a day before the real start must not be covered by the swapped 10-day span."""
    span = {"scope": "рік", "kind": "period", "from": "2027-11-20", "to": "2027-11-10",
            "weight": 4, "bodies": "Нептун", "meaning": "Річний фон.", "natal": None}
    out = mood2.wide_relevant([span], date(2027, 11, 15), cap=3)
    assert out["period"] == [] and not out["dropped"]


# --- t1353: the t1344 swap only reached same-month inversions — a month text's span crossing
# a month boundary («з 5 жовтня до 14 листопада», extracted swapped) fell into the forward
# bump and became an ~11-month background inside a monthly forecast ------------------------

def test_a_cross_month_inverted_month_span_is_swapped_and_covers_its_day():
    """TC1 — the regression: the year bump lost the real October–November window."""
    span = {"scope": "місяць", "kind": "period", "from": "2026-11-14", "to": "2026-10-05",
            "weight": 4, "bodies": "Марс", "meaning": "Переплутані межі.", "natal": None}
    out = mood2.wide_relevant([span], date(2026, 11, 10), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Марс"]
    assert out["period"][0]["from"] == "2026-10-05"
    assert out["period"][0]["to"] == "2026-11-14"
    assert not out["dropped"]


def test_a_cross_month_inverted_month_span_does_not_become_an_eleven_month_period():
    """TC2 — the regression: a day after the true end was covered by the bogus span and
    spoken in ПЕРІОД every morning."""
    span = {"scope": "місяць", "kind": "period", "from": "2026-11-14", "to": "2026-10-05",
            "weight": 4, "bodies": "Марс", "meaning": "Переплутані межі.", "natal": None}
    out = mood2.wide_relevant([span], date(2026, 11, 20), cap=3)
    assert out["period"] == []
    assert not out["dropped"], "a day outside the swapped bounds simply is not covered"


def test_a_genuine_year_crossing_span_still_takes_the_bump():
    """TC3 — edge: December 20 → January 10 is the 21-day reading, not the 11-month swap."""
    span = {"scope": "місяць", "kind": "period", "from": "2026-12-20", "to": "2026-01-10",
            "weight": 4, "bodies": "Сатурн", "meaning": "Через новий рік.", "natal": None}
    out = mood2.wide_relevant([span], date(2026, 12, 25), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Сатурн"]
    assert out["period"][0]["from"] == "2026-12-20"
    assert out["period"][0]["to"] == "2027-01-10"


def test_a_year_scope_cross_month_inversion_stays_forward_only():
    """TC3b — edge: рік scope never swaps, whatever the months (t1321/t1347)."""
    span = {"scope": "рік", "kind": "period", "from": "2027-11-20", "to": "2027-03-10",
            "weight": 4, "bodies": "Нептун", "meaning": "Річний фон.", "natal": None}
    out = mood2.wide_relevant([span], date(2027, 12, 1), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Нептун"]
    assert out["period"][0]["from"] == "2027-11-20"
    assert out["period"][0]["to"] == "2028-03-10"


# --- t1371: the backward (t1320) branch must weigh the plain swap too ------------------------
# Both sibling inversion branches compare the calendar repair against the from/to swap and
# keep the shorter span; the year-back branch alone applied its repair unconditionally, so a
# swapped month-span ending in the day's month was moved a year back, no longer contained
# the day, and vanished with nothing in `dropped`.

def test_a_swapped_span_ending_in_the_days_month_is_swapped_not_year_bumped():
    """TC1 regression: «з 5 січня до 15 березня» returned as from=березень, to=січень."""
    span = {"scope": "місяць", "kind": "period", "from": "2027-03-15", "to": "2027-01-05",
            "weight": 4, "bodies": "Юпітер", "meaning": "Фон початку року.", "natal": None}
    out = mood2.wide_relevant([span], date(2027, 1, 10), cap=3)
    assert [e["bodies"] for e in out["period"]] == ["Юпітер"], \
        "the swapped background must reach the reading, not vanish silently"
    assert out["period"][0]["from"] == "2027-01-05"
    assert out["period"][0]["to"] == "2027-03-15"
    assert not out["dropped"]
