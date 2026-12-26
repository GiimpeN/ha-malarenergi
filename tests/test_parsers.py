"""Parsning av BFF-svar och lokala dagsaggregat."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from custom_components.malarenergi.indoor import parse_indoor_statistics

TZ = ZoneInfo("Europe/Stockholm")


def _series(rows):
    return {"data": [{"values": rows}]}


def test_parse_hourly_skips_incomplete_and_converts_mwh(coordinator):
    payload = _series(
        [
            {"key": "consumption", "x": "2026-12-21T22:00:00Z", "y": 0.004, "isIncompleteValue": False},
            {"key": "cost", "x": "2026-12-21T22:00:00Z", "y": 5.25},
            {"key": "consumption", "x": "2026-12-21T23:00:00Z", "y": 0.5, "isIncompleteValue": True},
        ]
    )
    hourly = coordinator.parse_hourly(payload)
    assert list(hourly) == [datetime(2026, 12, 21, 22, tzinfo=timezone.utc)]
    assert hourly[datetime(2026, 12, 21, 22, tzinfo=timezone.utc)] == {"kwh": 4.0, "cost": 5.25}


def test_hourly_days_aggregates_by_local_date_and_keeps_partial_days(coordinator):
    hourly = {
        datetime(2026, 12, 20, 23, tzinfo=timezone.utc): {"kwh": 2.0, "cost": 2.5},
        datetime(2026, 12, 21, 0, tzinfo=timezone.utc): {"kwh": 3.0, "cost": None},
        datetime(2026, 12, 21, 22, tzinfo=timezone.utc): {"kwh": 4.0, "cost": 5.0},
        datetime(2026, 12, 22, 22, tzinfo=timezone.utc): {"kwh": 9.0, "cost": 11.0},
    }
    days = coordinator.parse_hourly_days(hourly, TZ, today=date(2026, 12, 23))
    assert list(days) == [date(2026, 12, 21), date(2026, 12, 22)]
    # 23:00 UTC den 20:e är 00:00 lokal tid den 21:a. 22:00 UTC den 22:a är 23:00 lokal tid.
    assert days[date(2026, 12, 21)] == {"kwh": 9.0, "hours": 3, "cost": 7.5}
    assert days[date(2026, 12, 22)] == {"kwh": 9.0, "hours": 1, "cost": 11.0}


def test_parse_realtime_uses_latest_complete_hour_and_freshness(coordinator):
    now = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    payload = _series(
        [
            {"key": "mwh", "x": "2026-12-26T09:00:00Z", "y": 0.003},
            {"key": "mwh", "x": "2026-12-26T09:00:00Z", "y": 0.003},
            {"key": "flow", "x": "2026-12-26T09:00:00Z", "y": 0.27},
            {"key": "qwefficiency", "x": "2026-12-26T09:00:00Z", "y": 270.0},
            {"key": "mwh", "x": "2026-12-26T10:00:00Z", "y": 0.004, "isIncompleteValue": True},
            {"key": "mwh", "x": "2026-12-26T13:00:00Z", "y": 0.005},
        ]
    )
    realtime = coordinator.parse_realtime(payload, now)
    assert realtime is not None
    assert realtime["time"] == datetime(2026, 12, 26, 9, tzinfo=timezone.utc)
    assert realtime["power"] == 3.0
    assert realtime["flow"] == 0.27
    assert realtime["qw"] == 270.0
    assert realtime["age_hours"] == 3.0
    assert realtime["fresh"] is True
    assert coordinator.parse_realtime(None, now) is None


def test_parse_summary_selects_fjv_and_va(coordinator):
    payload = {
        "data": [
            {
                "summaries": [
                    {
                        "utilityCategoryType": {"name": "FJV"},
                        "meterValues": [{"degreeDayAdjustedQuantity": 2.345, "end": "2026-11-30"}],
                    },
                    {
                        "utilityCategoryType": {"name": "VA"},
                        "periodQuantity": 235.293,
                        "meterValues": [{"quantity": 16.929, "refQuantity": 16.522}],
                    },
                ]
            }
        ]
    }
    summary = coordinator.parse_summary(payload)
    assert summary["norm_kwh"] == 2345.0
    assert summary["water"] == 235.293
    assert summary["water_last_pct"] == 2.5


def test_indoor_statistics_maps_local_midnight_across_dst():
    stats = {
        "sensor.a": [
            {"start": datetime(2026, 3, 29, 0, tzinfo=TZ).timestamp(), "mean": 20.0},
            {"start": datetime(2026, 3, 30, 0, tzinfo=TZ).timestamp(), "mean": 22.0},
        ],
        "sensor.b": [
            {"start": datetime(2026, 3, 29, 12, tzinfo=timezone.utc).timestamp(), "mean": 21.0},
        ],
    }
    means = parse_indoor_statistics(stats, TZ)
    assert means == {date(2026, 3, 29): 20.5, date(2026, 3, 30): 22.0}
