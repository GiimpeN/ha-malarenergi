"""Fjärrvärmesensorer och inloggningsstatus.

Entity-id:n och enheterna följer de tidigare MQTT-sensorerna så att HA:s historik och
långtidsstatistik fortsätter på samma rader efter bytet.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfPower, UnitOfTemperature
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import AUTH_EXPIRED, AUTH_VALID, DOMAIN
from .coordinator import MalarenergiCoordinator

PREFIX = "malarenergi_fjarrvarme_"


@dataclass(frozen=True, kw_only=True)
class FjvSensor(SensorEntityDescription):
    value_key: str
    object_suffix: str


ENERGY = {
    "native_unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
    "device_class": SensorDeviceClass.ENERGY,
}
# Löpande fönster och jämförelser kan både öka och minska. Home Assistant tillåter
# därför inte energidevice_class tillsammans med state_class measurement här.
KWH_MEASURE = {
    "native_unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
    "state_class": SensorStateClass.MEASUREMENT,
}
KWH_CHANGE = dict(KWH_MEASURE)

SENSORS: tuple[FjvSensor, ...] = (
    FjvSensor(
        key="k",
        value_key="k",
        object_suffix="uppvarmning_kwh_graddag",
        name="Uppvärmning kWh/graddag",
        icon="mdi:radiator",
        native_unit_of_measurement="kWh/°C·dygn",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    FjvSensor(
        key="k_sasong",
        value_key="k_sasong",
        object_suffix="uppvarmning_kwh_graddag_sasong_sep_nu",
        name="Uppvärmning kWh/graddag (säsong, kräver 40 kalla dygn)",
        icon="mdi:radiator",
        native_unit_of_measurement="kWh/°C·dygn",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    FjvSensor(
        key="sasongsunderlag",
        value_key="sasongsunderlag",
        object_suffix="sasongsunderlag_kalla_dygn",
        name="Säsongsunderlag (kalla dygn)",
        icon="mdi:counter",
        native_unit_of_measurement="dygn",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    FjvSensor(
        key="bas",
        value_key="bas",
        object_suffix="basforbrukning_kwh_dag",
        name="Basförbrukning kWh/dag",
        icon="mdi:water-boiler",
        native_unit_of_measurement="kWh/dag",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    FjvSensor(
        key="r2",
        value_key="r2",
        object_suffix="modellens_forklaringsgrad",
        name="Modellens förklaringsgrad",
        icon="mdi:chart-bell-curve",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    FjvSensor(
        key="dd30",
        value_key="dd30",
        object_suffix="graddagar_senaste_30_dagar",
        name="Graddagar senaste 30 dagar",
        icon="mdi:thermometer-lines",
        native_unit_of_measurement="°C·dygn",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="kwh30",
        value_key="kwh30",
        object_suffix="forbrukning_senaste_30_dagar",
        name="Förbrukning senaste 30 dagar",
        icon="mdi:fire",
        **KWH_MEASURE,
    ),
    FjvSensor(
        key="total",
        value_key="total",
        object_suffix="fjarrvarme_totalt",
        name="Fjärrvärme totalt",
        icon="mdi:fire",
        **ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    FjvSensor(
        key="manad_kwh",
        value_key="manad_kwh",
        object_suffix="fjarrvarme_manad",
        name="Fjärrvärme innevarande månad",
        icon="mdi:calendar-month",
        **KWH_MEASURE,
    ),
    FjvSensor(
        key="manad_kr",
        value_key="manad_kr",
        object_suffix="fjarrvarme_manad_kostnad",
        name="Fjärrvärme månad kostnad",
        icon="mdi:cash",
        native_unit_of_measurement="kr",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="kr_per_dd",
        value_key="kr_per_dd",
        object_suffix="uppvarmningskostnad_kr_graddag",
        name="Uppvärmningskostnad kr/graddag",
        icon="mdi:cash-multiple",
        native_unit_of_measurement="kr/°C·dygn",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="norm_kwh",
        value_key="norm_kwh",
        object_suffix="fjarrvarme_normalarskorrigerad_manad",
        name="Fjärrvärme normalårskorrigerad (senaste avräknade månad)",
        icon="mdi:weather-sunny",
        **KWH_MEASURE,
    ),
    FjvSensor(
        key="effekt",
        value_key="effekt",
        object_suffix="effekt_nu",
        name="Effekt (senaste avräknade timme)",
        icon="mdi:flash",
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="flode",
        value_key="flode",
        object_suffix="flode",
        name="Flöde (senaste avräknade timme)",
        icon="mdi:water-pump",
        native_unit_of_measurement="m³/h",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="avkylning",
        value_key="avkylning",
        object_suffix="avkylning_qw_effektivitet",
        name="Avkylning QW (senaste avräknade timme)",
        icon="mdi:snowflake-melt",
        native_unit_of_measurement="%",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="alder",
        value_key="alder",
        object_suffix="energidatats_alder",
        name="Energidatats ålder",
        icon="mdi:timer-alert-outline",
        native_unit_of_measurement="h",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    FjvSensor(
        key="temp30",
        value_key="temp30",
        object_suffix="utetemperatur_30_dygn",
        name="Utetemperatur 30 dygn",
        icon="mdi:thermometer",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="vatten",
        value_key="vatten",
        object_suffix="vatten_manad",
        name="Vatten i år",
        icon="mdi:water",
        native_unit_of_measurement="m³",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    FjvSensor(
        key="senast",
        value_key="senast",
        object_suffix="senaste_hamtning",
        name="Senaste hämtning",
        icon="mdi:clock-check",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    FjvSensor(
        key="matvarde",
        value_key="matvarde",
        object_suffix="senaste_matvarde",
        name="Senaste mätvärde",
        icon="mdi:calendar-check",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    FjvSensor(
        key="energidata",
        value_key="energidata",
        object_suffix="energidata_senaste_avraknade_timme",
        name="Energidata senaste avräknade timme",
        icon="mdi:timer-sand",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    FjvSensor(
        key="k30",
        value_key="k30",
        object_suffix="uppvarmning_kwh_graddag_30_dygn",
        name="Uppvärmning kWh/graddag (30 dygn)",
        icon="mdi:radiator",
        native_unit_of_measurement="kWh/°C·dygn",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    FjvSensor(
        key="besparing_kwh",
        value_key="besparing_kwh",
        object_suffix="atgard_besparing_kwh_ar",
        name="Atgärd: besparing kWh/år",
        icon="mdi:leaf",
        native_unit_of_measurement="kWh/år",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="besparing_kr",
        value_key="besparing_kr",
        object_suffix="atgard_besparing_kr_ar",
        name="Atgärd: besparing kr/år",
        icon="mdi:cash-check",
        native_unit_of_measurement="kr/år",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="gradtimmar30",
        value_key="gradtimmar30",
        object_suffix="gradtimmar_senaste_30_dagar",
        name="Gradtimmar senaste 30 dagar",
        icon="mdi:timer-outline",
        native_unit_of_measurement="°C·h",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="k_timvis_30d",
        value_key="k_timvis_30d",
        object_suffix="uppvarmning_kwh_graddag_timvis_30_dygn",
        name="Uppvärmning kWh/graddag (timvis, 30 dygn)",
        icon="mdi:radiator",
        native_unit_of_measurement="kWh/°C·dygn",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    FjvSensor(
        key="forandring30",
        value_key="forandring30",
        object_suffix="forandring_mot_samma_period_i_fjol_30_dygn",
        name="Förändring mot samma period i fjol (30 dygn)",
        icon="mdi:chart-line-variant",
        **KWH_CHANGE,
    ),
    FjvSensor(
        key="forandring_dag",
        value_key="forandring_dag",
        object_suffix="forandring_mot_samma_dygn_i_fjol",
        name="Förändring mot samma dygn i fjol",
        icon="mdi:calendar-today",
        **KWH_CHANGE,
    ),
    FjvSensor(
        key="forandring7",
        value_key="forandring7",
        object_suffix="forandring_mot_samma_period_i_fjol_7_dygn",
        name="Förändring mot samma period i fjol (7 dygn)",
        icon="mdi:flash",
        **KWH_CHANGE,
    ),
    FjvSensor(
        key="forandring14",
        value_key="forandring14",
        object_suffix="forandring_mot_samma_period_i_fjol_14_dygn",
        name="Förändring mot samma period i fjol (14 dygn)",
        icon="mdi:chart-timeline-variant",
        **KWH_CHANGE,
    ),
    FjvSensor(
        key="ua",
        value_key="ua",
        object_suffix="varmeforlustkoefficient_innetemp_oberoende",
        name="Värmeförlustkoefficient (innetemp-oberoende)",
        icon="mdi:home-thermometer",
        native_unit_of_measurement="W/K",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    FjvSensor(
        key="forandring_just",
        value_key="forandring_just",
        object_suffix="forandring_mot_i_fjol_innetemp_justerad_30_dygn",
        name="Förändring mot i fjol, innetemp-justerad (30 dygn)",
        icon="mdi:home-thermometer-outline",
        **KWH_CHANGE,
    ),
    FjvSensor(
        key="forandring_ar",
        value_key="forandring_ar",
        object_suffix="forandring_mot_samma_period_i_fjol_i_ar",
        name="Förändring mot samma period i fjol (i år)",
        icon="mdi:calendar-range",
        **KWH_CHANGE,
    ),
    FjvSensor(
        key="besparing_timvis_kwh",
        value_key="besparing_timvis_kwh",
        object_suffix="atgard_timvis_besparing_kwh_ar",
        name="Åtgärd timvis: besparing kWh/år",
        icon="mdi:leaf",
        native_unit_of_measurement="kWh/år",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    FjvSensor(
        key="besparing_timvis_kr",
        value_key="besparing_timvis_kr",
        object_suffix="atgard_timvis_besparing_kr_ar",
        name="Åtgärd timvis: besparing kr/år",
        icon="mdi:cash-check",
        native_unit_of_measurement="kr/år",
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


def _device(entry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Mälarenergi fjärrvärme",
        manufacturer="Mälarenergi",
        model="Fjärrvärme",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url="https://mitt.malarenergi.se",
    )


class FjvSensorEntity(CoordinatorEntity[MalarenergiCoordinator], SensorEntity):
    _attr_has_entity_name = True
    entity_description: FjvSensor

    def __init__(self, coordinator: MalarenergiCoordinator, entry, description: FjvSensor) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = _device(entry)
        # Behåll MQTT-entiteternas id:n så att historik och statistik hänger ihop.
        self.entity_id = f"sensor.{PREFIX}{description.object_suffix}"

    @property
    def native_value(self) -> Any:
        return ((self.coordinator.data or {}).get("values") or {}).get(self.entity_description.value_key)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return ((self.coordinator.data or {}).get("attrs") or {}).get(self.entity_description.value_key)


class AuthStatusSensor(CoordinatorEntity[MalarenergiCoordinator], SensorEntity):
    """Alltid tillgänglig, även när datahämtningen är pausad av en utgången inloggning."""

    _attr_has_entity_name = True
    _attr_name = "Inloggning"
    _attr_icon = "mdi:account-check"

    def __init__(self, coordinator: MalarenergiCoordinator, entry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_inloggning"
        self._attr_device_info = _device(entry)
        self.entity_id = f"sensor.{PREFIX}inloggning"

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str:
        return self.coordinator.auth_status

    @property
    def icon(self) -> str:
        return "mdi:account-alert" if self.coordinator.auth_status == AUTH_EXPIRED else "mdi:account-check"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        tokens = self._entry.data.get("tokens") or {}
        expires = tokens.get("expires_at")
        return {
            "inloggning_giltig": self.coordinator.auth_status == AUTH_VALID,
            "datahämtning_pausad": self.coordinator.auth_paused,
            "fel": self.coordinator.auth_error,
            "åtkomsttoken_giltig_till": (
                datetime.fromtimestamp(float(expires), tz=timezone.utc) if isinstance(expires, (int, float)) else None
            ),
        }


async def async_setup_entry(hass, entry, async_add_entities: Callable) -> None:
    coordinator: MalarenergiCoordinator = entry.runtime_data
    async_add_entities(
        [FjvSensorEntity(coordinator, entry, description) for description in SENSORS]
        + [AuthStatusSensor(coordinator, entry)]
    )
