"""Rena energiberäkningar: hela dygn, jämförelser och totalgolv."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

import pytest

from custom_components.malarenergi.energy import analyze_energy, calendar_last_year, linreg


def test_linreg_exact_line():
    result = linreg([(0, 20), (1, 23), (2, 26), (3, 29), (4, 32), (5, 35), (6, 38), (7, 41), (8, 44), (9, 47)])
    assert result is not None
    assert result["k"] == pytest.approx(3.0)
    assert result["bas"] == pytest.approx(20.0)
    assert result["r2"] == pytest.approx(1.0)
    assert result["n"] == 10


def _synthetic_days():
    daily = {}
    daily_temp = {}
    indoor = {}
    start = date(2025, 1, 1)
    end = date(2026, 12, 23)
    day = start
    while day <= end:
        dd = 10 + 8 * math.sin(2 * math.pi * day.timetuple().tm_yday / 365)
        temp = 17 - dd
        daily[day] = {"kwh": 20 + 3 * dd, "cost": (20 + 3 * dd) * 1.25, "hours": 24}
        daily_temp[day] = temp
        indoor[day] = 21.0
        day += timedelta(days=1)
    # En ofullständig dag med orimligt hög förbrukning får aldrig bli "senaste hela dygn".
    daily[date(2026, 12, 24)] = {"kwh": 99999.0, "cost": None, "hours": 10}
    daily_temp[date(2026, 12, 24)] = -30.0
    daily[date(2026, 12, 25)] = {"kwh": 0.0, "cost": None, "hours": 24}
    daily_temp[date(2026, 12, 25)] = 5.0
    return daily, daily_temp, indoor


def test_energy_uses_complete_days_and_fills_comparisons():
    daily, daily_temp, indoor = _synthetic_days()
    today = date(2026, 12, 26)
    result = analyze_energy(
        today=today,
        fetched_at=datetime(2026, 12, 26, 12, tzinfo=timezone.utc),
        daily=daily,
        daily_temp=daily_temp,
        hourly={},
        hourly_temp={},
        indoor=indoor,
        previous_total=0.0,
    )
    values = result["values"]
    assert result["latest_day"] == date(2026, 12, 23)
    assert values["k"] == pytest.approx(3.0, abs=0.001)
    assert values["bas"] == pytest.approx(20.0, abs=0.01)
    assert values["r2"] == pytest.approx(100.0)
    for key in ("forandring30", "forandring7", "forandring14", "forandring_dag", "forandring_ar"):
        assert values[key] is not None, key
    # Månaden räknar bara hela dygn, inte den partiella 10-timmarsdagen.
    month_days = [date(2026, 12, d) for d in range(1, 24)]
    assert values["manad_kwh"] == pytest.approx(sum(daily[d]["kwh"] for d in month_days), abs=0.1)
    assert values["manad_kr"] == pytest.approx(sum(daily[d]["cost"] for d in month_days), abs=1.0)
    assert values["forandring_just"] is not None
    assert values["ua"] == pytest.approx(125.0, abs=0.2)
    assert values["forandring30"] == pytest.approx(0.0, abs=0.2)
    # Den ofullständiga dagen bidrar till rå total men inte till modell, fönster eller besparing.
    assert values["total"] == pytest.approx(sum(row["kwh"] for row in daily.values()))


def test_total_never_decreases_below_persisted_floor():
    daily = {
        date(2026, 12, 22): {"kwh": 100.0, "cost": None, "hours": 24},
        date(2026, 12, 23): {"kwh": 120.0, "cost": None, "hours": 24},
    }
    result = analyze_energy(
        today=date(2026, 12, 26),
        fetched_at=datetime(2026, 12, 26, 12, tzinfo=timezone.utc),
        daily=daily,
        daily_temp={date(2026, 12, 22): -5.0, date(2026, 12, 23): -5.0},
        hourly={},
        hourly_temp={},
        previous_total=42125.0,
    )
    assert result["values"]["total"] == 42125.0
    assert result["attrs"]["total"]["raknad_kwh"] == 220.0


def test_month_cost_is_unknown_when_any_complete_day_lacks_cost():
    daily, daily_temp, indoor = _synthetic_days()
    daily[date(2026, 12, 23)]["cost"] = None
    result = analyze_energy(
        today=date(2026, 12, 26),
        fetched_at=datetime(2026, 12, 26, 12, tzinfo=timezone.utc),
        daily=daily,
        daily_temp=daily_temp,
        hourly={},
        hourly_temp={},
        indoor=indoor,
    )
    assert result["values"]["manad_kwh"] is not None
    assert result["values"]["manad_kr"] is None
    assert result["values"]["kr_per_dd"] is None


def test_fast_window_does_not_rename_thirty_day_indoor_comparison():
    daily, daily_temp, indoor = _synthetic_days()
    result = analyze_energy(
        today=date(2026, 12, 26),
        fetched_at=datetime(2026, 12, 26, 12, tzinfo=timezone.utc),
        daily=daily,
        daily_temp=daily_temp,
        hourly={},
        hourly_temp={},
        indoor=indoor,
        fast_days=7,
    )
    assert result["attrs"]["dd30"]["period"] == "senaste 7 hela dygnen"
    assert result["attrs"]["dd30"]["dygn"] == 7
    assert result["attrs"]["forandring_just"]["period"] == "senaste 30 hela dygnen"


def test_calendar_last_year_handles_leap_day():
    assert calendar_last_year(date(2024, 2, 29)) == date(2023, 2, 28)
    assert calendar_last_year(date(2026, 12, 23)) == date(2025, 12, 23)
