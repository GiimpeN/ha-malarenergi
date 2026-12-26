"""Koordinator för fjärrvärme, väder och mätvärden."""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import AuthError, MalarenergiClient, MalarenergiError
from .const import (
    AUTH_EXPIRED,
    AUTH_VALID,
    CONF_CUSTOMER_ID,
    CONF_FACILITY_KEY,
    CONF_METERING_POINT_ID,
    DEFAULT_FAST_DAYS,
    DEFAULT_HISTORY_START,
    DEFAULT_INDOOR_SENSORS,
    DEFAULT_INDOOR_START,
    DEFAULT_MEASURE_DATES,
    DEFAULT_MIN_HOURS,
    DEFAULT_NORMAL_DD,
    DEFAULT_POLL_MINUTES,
    DEFAULT_PRICE,
    DEFAULT_TAU,
    DEFAULT_THRESHOLD,
    DOMAIN,
)
from .energy import analyze_energy
from .indoor import async_fetch_indoor_means

_LOGGER = logging.getLogger(__name__)


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _flatten_values(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [value for row in (payload or {}).get("data", []) for value in row.get("values", [])]


def parse_daily(payload: dict[str, Any] | None, tz: ZoneInfo, today: date) -> dict[date, dict[str, float | None]]:
    """Dagvärden per lokal dag. Partiella dagar och dagens siffra räknas aldrig som hela."""
    rows: dict[datetime, dict[str, Any]] = {}
    for value in _flatten_values(payload):
        raw_x = value.get("x") or value.get("timestamp")
        if not raw_x:
            continue
        key = parse_dt(raw_x).replace(minute=0, second=0, microsecond=0)
        rows.setdefault(key, {})[value.get("key", "")] = value
    daily: dict[date, dict[str, float]] = {}
    for at, keys in rows.items():
        day = at.astimezone(tz).date()
        if day >= today:
            continue
        consumption = keys.get("consumption")
        if not consumption or consumption.get("isIncompleteValue") is True:
            continue
        try:
            kwh = float(consumption.get("y")) * 1000
        except (TypeError, ValueError):
            continue
        cost_row = keys.get("cost")
        cost: float | None = None
        if cost_row and cost_row.get("isIncompleteValue") is not True:
            try:
                cost = float(cost_row.get("y"))
            except (TypeError, ValueError):
                cost = None
        daily[day] = {"kwh": max(0.0, kwh), "cost": cost}
    return daily


def parse_daily_temperature(payload: dict[str, Any] | None, tz: ZoneInfo) -> dict[date, float]:
    out: dict[date, float] = {}
    for value in (payload or {}).get("values", []):
        try:
            out[parse_dt(value["timestamp"]).astimezone(tz).date()] = float(value["value"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def parse_hourly(payload: dict[str, Any] | None) -> dict[datetime, dict[str, float]]:
    groups: dict[datetime, dict[str, dict[str, Any]]] = {}
    for value in _flatten_values(payload):
        raw_x = value.get("x") or value.get("timestamp")
        if not raw_x:
            continue
        at = parse_dt(raw_x).replace(minute=0, second=0, microsecond=0)
        groups.setdefault(at, {})[value.get("key", "")] = value
    out: dict[datetime, dict[str, float]] = {}
    for at, keys in groups.items():
        consumption = keys.get("consumption")
        if not consumption or consumption.get("isIncompleteValue") is True:
            continue
        try:
            kwh = float(consumption.get("y")) * 1000
        except (TypeError, ValueError):
            continue
        cost_row = keys.get("cost")
        cost = None
        try:
            if cost_row and cost_row.get("isIncompleteValue") is not True:
                cost = float(cost_row.get("y"))
        except (TypeError, ValueError):
            cost = None
        out[at] = {"kwh": max(0.0, kwh), "cost": cost}
    return out


def parse_hourly_days(
    hourly: dict[datetime, dict[str, float]], tz: ZoneInfo, today: date
) -> dict[date, dict[str, float | int | None]]:
    """Bygg hela och delvisa lokala dygn ur timvärdena, som collectorn gjorde."""
    out: dict[date, dict[str, float | int | None]] = {}
    for at, row in hourly.items():
        kwh = row.get("kwh")
        if kwh is None:
            continue
        day = at.astimezone(tz).date()
        if day >= today:
            continue
        bucket = out.setdefault(day, {"kwh": 0.0, "hours": 0, "cost": 0.0, "cost_hours": 0})
        bucket["kwh"] = float(bucket["kwh"]) + float(kwh)
        bucket["hours"] = int(bucket["hours"]) + 1
        cost = row.get("cost")
        if cost is not None:
            bucket["cost"] = float(bucket["cost"]) + float(cost)
            bucket["cost_hours"] = int(bucket["cost_hours"]) + 1
    for bucket in out.values():
        if bucket["cost_hours"] == 0:
            bucket["cost"] = None
        bucket.pop("cost_hours", None)
    return out


def parse_hourly_temperature(payload: dict[str, Any] | None) -> dict[datetime, float]:
    out: dict[datetime, float] = {}
    for value in (payload or {}).get("values", []):
        try:
            at = parse_dt(value["timestamp"]).replace(minute=0, second=0, microsecond=0)
            out[at] = float(value["value"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def parse_realtime(payload: dict[str, Any] | None, now: datetime) -> dict[str, Any] | None:
    """Senaste avräknade timmen ur FJVE. Aldrig en påhittad nolla."""
    values = [
        v
        for v in _flatten_values(payload)
        if v.get("key") == "mwh" and v.get("isIncompleteValue") is not True and v.get("x") and (v.get("y") is not None)
    ]
    usable: list[tuple[datetime, dict[str, Any]]] = []
    for v in values:
        try:
            at = parse_dt(v["x"])
        except (TypeError, ValueError):
            continue
        if at <= now:
            usable.append((at, v))
    if not usable:
        return None
    usable.sort(key=lambda pair: pair[0])
    at, last = usable[-1]
    # Samla värdena för exakt samma tidpunkt, oavsett key.
    peer: dict[str, float] = {}
    for v in _flatten_values(payload):
        try:
            if parse_dt(v["x"]) != at:
                continue
            peer[str(v.get("key"))] = float(v["y"])
        except (KeyError, TypeError, ValueError):
            continue
    age = max(0.0, (now - at).total_seconds() / 3600)
    return {
        "time": at,
        "power": float(last.get("y")) * 1000,
        "flow": peer.get("flow"),
        "qw": peer.get("qwefficiency"),
        "age_hours": age,
        "fresh": age <= 6,
    }


def parse_summary(payload: dict[str, Any] | None) -> dict[str, float | None]:
    summaries = [item for page in (payload or {}).get("data", []) for item in page.get("summaries", [])]
    fjv = next((s for s in summaries if s.get("utilityCategoryType", {}).get("name") == "FJV"), None)
    va = next((s for s in summaries if s.get("utilityCategoryType", {}).get("name") == "VA"), None)
    out: dict[str, float | None] = {"norm_kwh": None, "water": None}
    if fjv:
        last = (fjv.get("meterValues") or [{}])[-1]
        adjusted = last.get("degreeDayAdjustedQuantity")
        if isinstance(adjusted, (int, float)) and not isinstance(adjusted, bool):
            out["norm_kwh"] = float(adjusted) * 1000
        out["norm_period"] = last.get("end")
    if va:
        out["water"] = _num(va.get("periodQuantity"))
        last = (va.get("meterValues") or [{}])[-1]
        out["water_last"] = _num(last.get("quantity"))
        out["water_last_prev"] = _num(last.get("refQuantity"))
        current, previous = out["water_last"], out["water_last_prev"]
        if current is not None and previous:
            out["water_last_pct"] = round((current / previous - 1) * 100, 1)
    return out


def _num(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _chunks(start: date, end: date, days: int):
    cur = start
    while cur <= end:
        nxt = min(end, cur + timedelta(days=days))
        yield cur, nxt
        cur = nxt + timedelta(days=1)


def _local_midnight(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=tz)


def _merge(payloads: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"data": []}
    merged_values: list[dict[str, Any]] = []
    for payload in payloads:
        out["data"].extend(payload.get("data", []))
        merged_values.extend(payload.get("values", []))
    if merged_values:
        out["values"] = merged_values
    return out


class MalarenergiCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: MalarenergiClient) -> None:
        minutes = int(entry.options.get("poll_minutes", DEFAULT_POLL_MINUTES))
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN}_fjv", update_interval=timedelta(minutes=minutes), config_entry=entry
        )
        self.entry = entry
        self.client = client
        self.tz = ZoneInfo(hass.config.time_zone)
        self.auth_paused = False
        self.auth_error: str | None = None
        self.entry_options = dict(entry.options)
        self._store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.energy_state")
        self._previous_total = 0.0
        self._state_loaded = False
        self.facility_key = str(entry.data.get(CONF_FACILITY_KEY, ""))
        self.metering_point_id = str(entry.data.get(CONF_METERING_POINT_ID, ""))
        self.customer_id = str(entry.data.get(CONF_CUSTOMER_ID) or "")

    async def _get(self, path: str, **params: Any) -> Any:
        return await self.client.get(path.format(cid=self.client.customer_id or self.customer_id), **params)

    async def _load_cumulative(self) -> None:
        if self._state_loaded:
            return
        stored = await self._store.async_load() or {}
        previous = float(stored.get("total_published", 0.0) or 0.0)
        old_sensor = self.hass.states.get("sensor.malarenergi_fjarrvarme_fjarrvarme_totalt")
        if old_sensor is not None:
            try:
                previous = max(previous, float(old_sensor.state))
            except (TypeError, ValueError):
                pass
        self._previous_total = previous
        self._state_loaded = True

    async def _series_chunks(
        self,
        service: str,
        resolution: str,
        start: date,
        end: date,
        days: int,
        *,
        realtime: bool = False,
    ) -> dict[str, Any]:
        payloads: list[dict[str, Any]] = []
        for first, last in _chunks(start, end, days):
            payloads.append(
                await self.client.fjv_series(
                    self.facility_key,
                    self.metering_point_id,
                    resolution,
                    _local_midnight(first, self.tz),
                    _local_midnight(last + timedelta(days=1), self.tz),
                    realtime=realtime,
                    service=service,
                )
            )
        return _merge(payloads)

    async def _weather_chunks(self, resolution: str, start: date, end: date, days: int) -> dict[str, Any]:
        payloads: list[dict[str, Any]] = []
        for first, last in _chunks(start, end, days):
            payloads.append(
                await self.client.weather(
                    self.metering_point_id,
                    resolution,
                    _local_midnight(first, self.tz),
                    _local_midnight(last + timedelta(days=1), self.tz),
                )
            )
        return _merge(payloads)

    async def _async_update_data(self) -> dict[str, Any]:
        if self.auth_paused:
            # HA får försöka starta om uppdateringen så ofta det vill: här görs inga nätanrop förrän
            # en ny BankID-inloggning har laddat om posten med nya tokens.
            raise ConfigEntryAuthFailed(self.auth_error or "Inloggningen är utgången")
        try:
            await self._load_cumulative()
            if not self.client.customer_id:
                await self.client.account()
            now = datetime.now(timezone.utc)
            today = now.astimezone(self.tz).date()
            options = self.entry.options
            history_start = _parse_date(options.get("history_start") or DEFAULT_HISTORY_START, today)
            tomorrow = today + timedelta(days=1)

            fast_days_count = fast_days(options)
            hourly_start = min(today - timedelta(days=fast_days_count), history_start)
            hourly_payload = await self._series_chunks("fjv", "hour", hourly_start, tomorrow, 180)
            hourly = parse_hourly(hourly_payload)
            daily = parse_hourly_days(hourly, self.tz, today)
            if not any(int(row["hours"]) >= 12 for row in daily.values()):
                raise UpdateFailed("Fjärrvärmeserien gav inga fullständiga dygn")
            temp_daily_payload = await self._weather_chunks("day", history_start, tomorrow, 180)
            daily_temp = parse_daily_temperature(temp_daily_payload, self.tz)

            hourly_temp_payload = await self._weather_chunks("hour", hourly_start, tomorrow, 180)
            hourly_temp = parse_hourly_temperature(hourly_temp_payload)

            indoor_sensors = options.get("indoor_sensors", list(DEFAULT_INDOOR_SENSORS))
            if isinstance(indoor_sensors, str):
                indoor_sensors = [part.strip() for part in indoor_sensors.split(",") if part.strip()]
            indoor_start = _parse_date(options.get("indoor_start") or DEFAULT_INDOOR_START, today)
            indoor = await async_fetch_indoor_means(
                self.hass,
                list(indoor_sensors),
                _local_midnight(indoor_start, self.tz),
                self.tz,
            )

            realtime = None
            try:
                realtime_payload = await self._realtime_payload(today)
                realtime = parse_realtime(realtime_payload, now)
            except AuthError:
                raise
            except MalarenergiError as err:
                _LOGGER.warning("Kunde inte hämta aktuell effekt/flöde, fortsätter med övrig data: %s", err)

            summary: dict[str, float | None] = {}
            try:
                summary = parse_summary(await self._get("/api/v3/dashboard/{cid}/metervalues/summary/current"))
            except AuthError:
                raise
            except MalarenergiError as err:
                _LOGGER.warning("Kunde inte hämta mätvärdessammanfattningen: %s", err)

            result = analyze_energy(
                today=today,
                fetched_at=now,
                daily=daily,
                daily_temp=daily_temp,
                hourly=hourly,
                hourly_temp=hourly_temp,
                realtime=realtime,
                summary=summary,
                previous_total=self._previous_total,
                price_per_kwh=float(options.get("price_per_kwh", DEFAULT_PRICE)),
                normal_degree_days=float(options.get("normal_degree_days", DEFAULT_NORMAL_DD)),
                threshold=float(options.get("threshold", DEFAULT_THRESHOLD)),
                fast_days=fast_days(options),
                tau=float(options.get("tau_hours", DEFAULT_TAU)),
                min_hours=int(options.get("min_hours", DEFAULT_MIN_HOURS)),
                measure_dates=options.get("measure_dates") or DEFAULT_MEASURE_DATES,
                indoor=indoor,
                tz=self.tz,
            )
            total = float((result.get("values") or {}).get("total") or 0.0)
            if total > self._previous_total:
                self._previous_total = total
                await self._store.async_save({"total_published": total})
            self.auth_paused = False
            self.auth_error = None
            persistent_notification.async_dismiss(self.hass, f"{DOMAIN}_{self.entry.entry_id}_auth")
            return result
        except AuthError as err:
            await self._pause_for_auth(err)
            raise ConfigEntryAuthFailed(str(err)) from err
        except MalarenergiError as err:
            raise UpdateFailed(str(err)) from err
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise UpdateFailed(f"Kunde inte hämta Mälarenergidata: {err}") from err

    async def _realtime_payload(self, today: date) -> dict[str, Any]:
        start = today - timedelta(days=3)
        return await self._series_chunks("fjve", "hour", start, today, 3, realtime=True)

    async def _pause_for_auth(self, err: Exception) -> None:
        if not self.auth_paused:
            self.auth_paused = True
            self.auth_error = f"Inloggningen är utgången: {err}"
            _LOGGER.warning("Inloggningen är utgången; pausar alla Mälarenergi-anrop tills ny BankID-inloggning görs")
            persistent_notification.async_create(
                self.hass,
                "Inloggningen mot Mälarenergi har gått ut. Öppna integrationen Mälarenergi och välj att logga in "
                "igen med BankID, eller tryck på knappen Logga in igen. Datahämtningen är pausad tills dess.",
                "Mälarenergi: inloggningen har gått ut",
                f"{DOMAIN}_{self.entry.entry_id}_auth",
            )
            self.entry.async_start_reauth(self.hass)

    @property
    def auth_status(self) -> str:
        return AUTH_EXPIRED if self.auth_paused else AUTH_VALID


def fast_days(options: dict[str, Any]) -> int:
    try:
        return max(1, int(options.get("fast_days", DEFAULT_FAST_DAYS)))
    except (TypeError, ValueError):
        return DEFAULT_FAST_DAYS


def _parse_date(value: Any, fallback: date) -> date:
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except ValueError:
        return fallback
    # Historikstarten får inte ligga i framtiden.
    return min(parsed, fallback)
