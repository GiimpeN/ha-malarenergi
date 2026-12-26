"""Innomhustemperatur från Home Assistants långtidsstatistik."""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

_LOGGER = logging.getLogger(__name__)


def parse_indoor_statistics(statistics: dict[str, list[dict[str, Any]]], tz: ZoneInfo) -> dict[date, float]:
    """Medel per lokal dag över de sensorer som har mätvärden den dagen."""
    per_day: dict[date, list[float]] = {}
    for rows in statistics.values():
        for row in rows:
            mean = row.get("mean")
            if not isinstance(mean, (int, float)) or isinstance(mean, bool):
                continue
            if not -10 <= float(mean) <= 45:
                continue
            start = row.get("start")
            if isinstance(start, (int, float)):
                at = datetime.fromtimestamp(start, tz=timezone.utc)
            elif isinstance(start, datetime):
                at = start.astimezone(timezone.utc)
            else:
                continue
            per_day.setdefault(at.astimezone(tz).date(), []).append(float(mean))
    return {day: sum(values) / len(values) for day, values in per_day.items() if 1 <= len(values) <= 100}


async def async_fetch_indoor_means(
    hass: Any, sensor_ids: list[str], start: datetime, tz: ZoneInfo
) -> dict[date, float]:
    """Hämtar dagliga medel från HA:s statistik. Saknad statistik ger tomt underlag."""
    wanted = {str(sensor_id) for sensor_id in sensor_ids if sensor_id}
    if not wanted:
        return {}
    try:
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import statistics_during_period

        rows = await get_instance(hass).async_add_executor_job(
            statistics_during_period, hass, start, None, wanted, "day", None, {"mean"}
        )
    except Exception as err:  # noqa: BLE001 - statistik är tillval och får aldrig stoppa datahämtningen
        _LOGGER.warning("Kunde inte läsa innetemperatur från HA:s statistik: %s", err)
        return {}
    return parse_indoor_statistics(rows or {}, tz)
