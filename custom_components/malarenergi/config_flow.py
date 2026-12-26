"""BankID-inloggning i ett formulärsteg och val av fjärrvärmemätare."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import NumberSelector, NumberSelectorConfig, SelectSelector, SelectSelectorConfig

from .api import MalarenergiClient, MalarenergiError
from .bankid_view import (
    BankIDOpenView,
    BankIDPageView,
    BankIDStateView,
    LoginAttempt,
    bankid_links,
    dismiss_login_notification,
    notify_login,
    notify_login_failure,
)
from .const import (
    CONF_CUSTOMER_ID,
    CONF_FACILITY_KEY,
    CONF_FACILITY_NAME,
    CONF_METERING_POINT_ID,
    CONF_TOKENS,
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

_VIEWS_REGISTERED = "malarenergi_views"


class MalarenergiConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._attempt: LoginAttempt | None = None
        self._tokens: dict[str, Any] | None = None
        self._customer_id: str | None = None
        self._facilities: dict[str, dict[str, Any]] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> MalarenergiOptionsFlow:
        return MalarenergiOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="user")
        return await self.async_step_bankid()

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        self._abort_other_entry_flows()
        return await self.async_step_bankid()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        # Home Assistants Reconfigure-knapp startar ett reconfigure-flöde, inte reauth.
        self._abort_other_entry_flows()
        return await self.async_step_bankid()

    def _abort_other_entry_flows(self) -> None:
        """Låt knappen och Reconfigure dela på samma inloggning även när Reconfigure startar ett nytt flöde."""
        entry_id = self.context.get("entry_id")
        if not entry_id:
            return
        for flow in self.hass.config_entries.flow.async_progress_by_handler(
            DOMAIN, match_context={"entry_id": entry_id}, include_uninitialized=True
        ):
            if flow["flow_id"] != self.flow_id and flow.get("context", {}).get("source") in (
                "reauth",
                "reconfigure",
            ):
                self.hass.config_entries.flow.async_abort(flow["flow_id"])

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_bankid()

    async def async_step_bankid(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._attempt is None:
            if not self.hass.data.get(_VIEWS_REGISTERED):
                self.hass.http.register_view(BankIDPageView())
                self.hass.http.register_view(BankIDStateView())
                self.hass.http.register_view(BankIDOpenView())
                self.hass.data[_VIEWS_REGISTERED] = True
            self._attempt = LoginAttempt(self.hass, self.flow_id)
            self._attempt.start()
            notify_login(self.hass, self._attempt, self.flow_id)
            return self._bankid_form()
        # LoginAttempt fortsätter flödet med tom input när BankID-ordern är klar. HA visar
        # formulärsteget i appen, med klickbara länkar, till skillnad från externa steg vars
        # generiska text inte gav användaren någon väg till BankID på telefonen.
        if self._attempt.done:
            return await self.async_step_finish()
        return self._bankid_form(errors={"base": "bankid_pending"} if user_input is not None else None)

    def _bankid_form(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="bankid",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders=bankid_links(self._attempt),
        )

    async def async_step_bankid_failed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Felsteget har bara en knapp: försök igen startar en ny BankID-order."""
        if self._attempt:
            self._attempt.cancel()
            self._attempt = None
        return await self.async_step_bankid()

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        dismiss_login_notification(self.hass, self.flow_id)
        attempt, self._attempt = self._attempt, None
        if attempt is None or attempt.tokens is None:
            notify_login_failure(self.hass, self.flow_id, (attempt.message if attempt else None) or "Okänt fel")
            return self.async_show_form(
                step_id="bankid_failed",
                data_schema=vol.Schema({}),
                description_placeholders={"error": attempt.message if attempt else ""},
            )
        client = MalarenergiClient(async_get_clientsession(self.hass), attempt.tokens)
        try:
            await client.account()
            if self.source not in ("reauth", "reconfigure"):
                facilities = await client.facilities()
        except MalarenergiError:
            return self._bankid_failed_form("Kunde inte hämta kontot från Mälarenergi. Försök igen.")
        if not client.customer_id:
            return self._bankid_failed_form("Kunde inte hämta kontot från Mälarenergi. Försök igen.")
        self._tokens = client.tokens.as_dict()
        self._customer_id = str(client.customer_id)
        if self.source in ("reauth", "reconfigure"):
            entry = self._get_reauth_entry() if self.source == "reauth" else self._get_reconfigure_entry()
            expected = str(entry.unique_id or entry.data.get(CONF_CUSTOMER_ID) or "")
            if expected and self._customer_id != expected:
                return self._bankid_failed_form(
                    "Inloggningen gäller ett annat Mälarenergikonto än det integrationen är kopplad till. "
                    "Försök igen med rätt konto."
                )
            return self.async_update_reload_and_abort(
                entry,
                data={**entry.data, CONF_TOKENS: self._tokens, CONF_CUSTOMER_ID: self._customer_id},
            )
        self._facilities = {}
        for facility in facilities:
            point = next(
                (
                    mp
                    for mp in facility.get("meteringPoints", [])
                    if (mp.get("utilityType") or {}).get("name") == "FJV"
                    and mp.get("meteringPointType", {}).get("name", "CONSUMPTION") == "CONSUMPTION"
                ),
                None,
            )
            if not facility.get("facilityKey") or point is None:
                continue
            address = (facility.get("address") or {}).get("displayName") or facility["facilityKey"]
            self._facilities[facility["facilityKey"]] = {
                "name": address,
                "metering_point_id": str(point["meteringPointId"]),
            }
        if not self._facilities:
            return self.async_abort(reason="no_facility")
        if len(self._facilities) == 1:
            return await self._async_create_entry(next(iter(self._facilities)))
        return self._facility_form()

    def _bankid_failed_form(self, message: str) -> ConfigFlowResult:
        notify_login_failure(self.hass, self.flow_id, message)
        return self.async_show_form(
            step_id="bankid_failed",
            data_schema=vol.Schema({}),
            description_placeholders={"error": message},
        )

    async def async_step_facility(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self._facility_form()
        return await self._async_create_entry(user_input["facility"])

    def _facility_form(self) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="facility",
            data_schema=vol.Schema(
                {
                    vol.Required("facility"): SelectSelector(
                        SelectSelectorConfig(
                            options=[{"value": key, "label": value["name"]} for key, value in self._facilities.items()]
                        )
                    )
                }
            ),
        )

    async def _async_create_entry(self, facility_key: str) -> ConfigFlowResult:
        facility = self._facilities[facility_key]
        data = {
            CONF_TOKENS: self._tokens,
            CONF_CUSTOMER_ID: self._customer_id,
            CONF_FACILITY_KEY: facility_key,
            CONF_FACILITY_NAME: facility["name"],
            CONF_METERING_POINT_ID: facility["metering_point_id"],
        }
        await self.async_set_unique_id(self._customer_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=f"Mälarenergi {facility['name']}", data=data)

    def async_remove(self) -> None:
        if self._attempt:
            self._attempt.cancel()
        dismiss_login_notification(self.hass, self.flow_id)


class MalarenergiOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            options = dict(user_input)
            options["measure_dates"] = [
                part.strip() for part in str(options.get("measure_dates", "")).split(",") if part.strip()
            ]
            options["indoor_sensors"] = [
                part.strip() for part in str(options.get("indoor_sensors", "")).split(",") if part.strip()
            ]
            return self.async_create_entry(data=options)
        current = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        "poll_minutes", default=current.get("poll_minutes", DEFAULT_POLL_MINUTES)
                    ): NumberSelector(NumberSelectorConfig(min=5, max=1440, step=1, unit_of_measurement="min")),
                    vol.Optional("price_per_kwh", default=current.get("price_per_kwh", DEFAULT_PRICE)): NumberSelector(
                        NumberSelectorConfig(min=0, max=100, step=0.001, unit_of_measurement="kr/kWh")
                    ),
                    vol.Optional("threshold", default=current.get("threshold", DEFAULT_THRESHOLD)): NumberSelector(
                        NumberSelectorConfig(min=0, max=30, step=0.5, unit_of_measurement="°C")
                    ),
                    vol.Optional(
                        "normal_degree_days", default=current.get("normal_degree_days", DEFAULT_NORMAL_DD)
                    ): NumberSelector(NumberSelectorConfig(min=100, max=10000, step=10, unit_of_measurement="°C·dygn")),
                    vol.Optional("fast_days", default=current.get("fast_days", DEFAULT_FAST_DAYS)): NumberSelector(
                        NumberSelectorConfig(min=7, max=90, step=1, unit_of_measurement="dygn")
                    ),
                    vol.Optional("tau_hours", default=current.get("tau_hours", DEFAULT_TAU)): NumberSelector(
                        NumberSelectorConfig(min=1, max=72, step=1, unit_of_measurement="h")
                    ),
                    vol.Optional("min_hours", default=current.get("min_hours", DEFAULT_MIN_HOURS)): NumberSelector(
                        NumberSelectorConfig(min=48, max=2000, step=1)
                    ),
                    vol.Optional("history_start", default=current.get("history_start", DEFAULT_HISTORY_START)): str,
                    vol.Optional(
                        "measure_dates",
                        default=", ".join(current.get("measure_dates", DEFAULT_MEASURE_DATES)),
                    ): str,
                    vol.Optional(
                        "indoor_sensors",
                        default=", ".join(current.get("indoor_sensors", DEFAULT_INDOOR_SENSORS)),
                    ): str,
                    vol.Optional(
                        "indoor_start",
                        default=current.get("indoor_start", DEFAULT_INDOOR_START),
                    ): str,
                }
            ),
        )
