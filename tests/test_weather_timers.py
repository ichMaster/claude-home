"""t1362 — the weather speaks twice a day: the morning forecast and one afternoon reading.

Six notifications a day was the owner's own complaint («погоди не треба так часто»,
2026-12-15). The units live under ~/.config/systemd/user, so these tests skip where they are
not installed rather than failing on a machine that only holds the repository.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

UNITS = Path.home() / ".config" / "systemd" / "user"


def unit(name):
    p = UNITS / name
    if not p.exists():
        pytest.skip(f"{name} is not installed on this machine")
    return p.read_text(encoding="utf-8")


def oncalendar(text):
    return [l.split("=", 1)[1].strip()
            for l in text.splitlines() if l.strip().startswith("OnCalendar=")]


def test_the_current_reading_fires_once_at_17():
    """TC1 regression: 11:00, 14:00, 20:00 and 23:00 are gone."""
    lines = oncalendar(unit("noos-weather.timer"))
    assert lines == ["*-*-* 17:00:00"], lines


def test_the_morning_forecast_still_fires_at_08():
    """TC2: the forecast is the one that carries the day."""
    assert oncalendar(unit("noos-weather-day.timer")) == ["*-*-* 08:00:00"]


@pytest.mark.parametrize("name", ["noos-weather.timer", "noos-weather-day.timer"])
def test_the_units_still_load(name):
    """TC3: a typo in OnCalendar must not silently disable the weather altogether."""
    unit(name)
    if not shutil.which("systemd-analyze"):
        pytest.skip("systemd-analyze is not available")
    r = subprocess.run(["systemd-analyze", "verify", str(UNITS / name)],
                       capture_output=True, text=True, timeout=60)
    assert "Failed to parse" not in (r.stderr + r.stdout)
    assert "Invalid" not in (r.stderr + r.stdout)
