"""t1354 — the digest's spoken power state must survive a 24:00 window end and speak the
whole schedule, not only intervals[0]. The logic lives in status/tools/loe_say.py as a pure
function exactly so it can be tested: digest.py is a script that runs every probe at import."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "status" / "tools"))

import loe_say                                                          # noqa: E402

TWO = [("08:00", "12:00"), ("15:30", "19:00")]


def test_a_window_ending_at_midnight_does_not_crash():
    """TC1 — the regression: strptime('24:00') raised ValueError and the digest died
    before sending anything, exactly during an evening outage."""
    s = loe_say.lines([("20:00", "24:00")], "23:30", "3.1", "")
    assert "Зараз світла немає" in s[0]
    assert "тридцять хвилин" in s[0]


def test_between_two_windows_the_next_outage_is_announced():
    """TC2 — the regression: at 13:00 the voice said «вже минули» while a 15:30 outage
    was still ahead, and the schedule named only the first window."""
    s = loe_say.lines(TWO, "13:00", "3.1", "")
    assert not any("минули" in x for x in s)
    assert "вимкнуть" in s[0] and "п'ятнадцятої тридцять" in s[0]
    sched = s[1]
    assert "восьмої" in sched and "п'ятнадцятої тридцять" in sched, \
        "the spoken schedule carries every window"


def test_inside_the_second_window_the_power_is_said_to_be_out():
    """TC3 — the regression: at 16:00, power off, the voice gave the all-clear."""
    s = loe_say.lines(TWO, "16:00", "3.1", "")
    assert "Зараз світла немає" in s[0]
    assert "дев'ятнадцятій" in s[0]


def test_before_and_after_the_whole_schedule():
    """TC4 — edge: the old single-window behaviour is kept at the edges."""
    before = loe_say.lines(TWO, "07:00", "3.1", "10:15")
    assert "вимкнуть" in before[0] and "восьмій" in before[0]
    assert any("оновлювали" in x for x in before)
    after = loe_say.lines(TWO, "20:00", "3.1", "")
    assert "минули" in after[0]
