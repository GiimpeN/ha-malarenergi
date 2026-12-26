"""Gamla och saknade realtidsvärden."""

from __future__ import annotations

from datetime import date, datetime, timezone

from custom_components.malarenergi.energy import analyze_energy


def _analyze(realtime):
    return analyze_energy(
        today=date(2026, 12, 26),
        fetched_at=datetime(2026, 12, 26, 15, 45, tzinfo=timezone.utc),
        daily={},
        daily_temp={},
        hourly={},
        hourly_temp={},
        realtime=realtime,
    )


def test_stale_realtime_shows_last_value_with_warning():
    result = _analyze(
        {
            "time": datetime(2026, 12, 23, 21, tzinfo=timezone.utc),
            "power": 1340.0,
            "flow": 0.23,
            "qw": 268.0,
            "age_hours": 66.8,
            "fresh": False,
        }
    )
    values = result["values"]
    assert values["effekt"] == 1340.0
    assert values["flode"] == 0.23
    assert values["avkylning"] == 268.0
    for key in ("effekt", "flode", "avkylning"):
        attrs = result["attrs"][key]
        assert attrs["aktuell"] is False
        assert attrs["alder_timmar"] == 66.8
        assert attrs["status"].startswith("gammalt värde:")


def test_fresh_realtime_is_marked_current():
    result = _analyze(
        {
            "time": datetime(2026, 12, 26, 13, tzinfo=timezone.utc),
            "power": 2100.0,
            "flow": 0.3,
            "qw": 270.0,
            "age_hours": 2.5,
            "fresh": True,
        }
    )
    for key in ("effekt", "flode", "avkylning"):
        assert result["attrs"][key]["aktuell"] is True
        assert result["attrs"][key]["status"] == "ok"


def test_missing_realtime_remains_unknown():
    result = _analyze(None)
    for key in ("effekt", "flode", "avkylning"):
        assert result["values"][key] is None
        assert result["attrs"][key]["status"] == "ingen avräknad timme"
